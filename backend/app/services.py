from datetime import datetime, timezone
from decimal import Decimal
from time import sleep
from sqlalchemy import select, or_
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm.exc import StaleDataError
from app.models import Customer, Contact, Opportunity, Activity, Task, User, AuditLog, AuthSession
from app.db import utcnow
from app.repositories import Repository
from app.core.permissions import crm_role, admin, scope, owner_scope
from app.core.exceptions import DomainError, fail
from app.core.security import hasher

MODELS = {
    "customers": Customer,
    "contacts": Contact,
    "opportunities": Opportunity,
    "activities": Activity,
    "tasks": Task,
}
PUBLIC_USER = {"id", "email", "display_name", "role", "manager_id", "is_active", "version"}


def serialize(obj):
    result = {}
    for column in obj.__table__.columns:
        key = column.name
        if isinstance(obj, User) and key not in PUBLIC_USER:
            continue
        value = getattr(obj, key)
        if isinstance(value, Decimal):
            value = format(value, ".2f")
        elif isinstance(value, datetime):
            value = value.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")
        result[key] = value
    return result


def activity_followup_text(record):
    return (record.get("visit_result") if record["type"] == "visit" else record["content"]) or ""


def opportunity_transition(old, new, role, reason=None):
    ordered = ["needs_confirmed", "solution", "negotiation"]
    if old == new:
        return
    if old in ("won", "lost"):
        if role != "manager" or not reason or new not in ordered:
            fail(409, "INVALID_TRANSITION", "终态重开须主管填写原因")
    elif new in ("won", "lost"):
        if old != "negotiation":
            fail(409, "INVALID_TRANSITION", "请先推进到商务谈判")
    elif ordered.index(new) < ordered.index(old):
        if not reason:
            fail(409, "INVALID_TRANSITION", "阶段回退必须填写原因")
    elif ordered.index(new) != ordered.index(old) + 1:
        fail(409, "INVALID_TRANSITION", "请按顺序推进阶段")


def task_transition(old, new):
    allowed = {
        "open": {"in_progress", "cancelled"},
        "in_progress": {"done", "cancelled"},
        "done": set(),
        "cancelled": set(),
    }
    if old != new and new not in allowed[old]:
        fail(409, "INVALID_TRANSITION", "不允许此任务状态转换")


def transaction(db, operation, unique_code="CONSTRAINT_CONFLICT"):
    for attempt in range(3):
        try:
            authorize_write = db.info.get("authorize_write")
            if authorize_write:
                authorize_write()
            value = operation()
            db.commit()
            return value
        except StaleDataError:
            db.rollback()
            fail(409, "VERSION_CONFLICT", "数据已更新，请重新加载")
        except IntegrityError as exc:
            db.rollback()
            code = getattr(exc.orig, "args", (None,))[0]
            if code == 1062:
                message = "邮箱已存在" if unique_code == "EMAIL_EXISTS" else "唯一值约束冲突"
                fail(409, unique_code, message)
            fail(422, "CONSTRAINT_CONFLICT", "数据不符合关联或字段约束")
        except OperationalError as exc:
            db.rollback()
            code = getattr(exc.orig, "args", [None])[0]
            if code in (1205, 1213) and attempt < 2:
                db.expire_all()
                sleep(0.03 * (attempt + 1))
                continue
            fail(503, "SERVICE_UNAVAILABLE", "数据库暂不可用，请稍后重试")
        except Exception:
            db.rollback()
            raise


class CRMService:
    def __init__(self, db, actor, request_id):
        self.db, self.actor, self.request_id = db, actor, request_id
        crm_role(actor)

    def audit(self, obj, action, fields, reason=None, transition=None, *, approval=None):
        changes = {"fields": sorted(fields), "version": obj.version}
        if reason is not None:
            changes["reason"] = reason
        if transition is not None:
            changes["transition"] = transition
        self.db.add(
            AuditLog(
                actor_id=self.actor.id,
                run_id=approval.run_id if approval else None,
                approval_id=approval.id if approval else None,
                entity_type=obj.__tablename__,
                entity_id=obj.id,
                action=action,
                request_id=self.request_id,
                changes=changes,
            )
        )

    def customer(self, identity, writing=False):
        query = select(Customer).where(Customer.id == identity, scope(self.actor))
        if writing:
            # Check the relationship again under row locks before modifying CRM data.
            query = query.with_for_update()
        customer = self.db.scalar(query.execution_options(populate_existing=True))
        if not customer:
            fail(404, "NOT_FOUND", "对象不存在或不可访问")
        if writing:
            owner = self.lock_user(customer.owner_id)
            if not self.can_access(self.actor, owner):
                fail(404, "NOT_FOUND", "对象不存在或不可访问")
        if writing and customer.archived_at:
            fail(409, "ARCHIVED", "归档客户不可写入")
        return customer

    def lock_user(self, identity):
        return self.db.scalar(
            select(User).where(User.id == identity).with_for_update().execution_options(populate_existing=True)
        )

    @staticmethod
    def can_access(user, owner):
        if not user or not user.is_active or user.role not in ("sales", "manager") or not owner:
            return False
        if user.id == owner.id:
            return True
        return user.role == "manager" and owner.is_active and owner.role == "sales" and owner.manager_id == user.id

    def access_user(self, identity, customer):
        user = self.lock_user(identity)
        owner = self.db.get(User, customer.owner_id)
        if not self.can_access(user, owner):
            fail(422, "INVALID_OWNER", "负责人必须具有该客户访问权")
        if user.id not in (customer.owner_id, self.actor.id) and not (
            self.actor.role == "manager" and user.manager_id == self.actor.id
        ):
            fail(422, "INVALID_OWNER", "负责人不在可分派范围")
        return user

    def owner_for_customer(self, identity):
        user = self.lock_user(identity)
        if (
            not user
            or not user.is_active
            or user.role == "admin"
            or not (
                user.id == self.actor.id
                or self.actor.role == "manager"
                and user.role == "sales"
                and user.manager_id == self.actor.id
            )
        ):
            fail(422, "INVALID_OWNER", "客户负责人必须为本人或直属销售")
        return user

    def related(self, model, identity, customer_id):
        if identity:
            query = Repository(self.db, model, self.actor).query() if self.actor.role == "sales" else select(model)
            obj = self.db.scalar(
                query.where(model.id == identity, model.customer_id == customer_id, model.archived_at.is_(None))
            )
            if not obj:
                fail(422, "INVALID_RELATION", "关联对象必须属于同一客户且未归档")

    def list(self, kind, filters, limit, cursor):
        if filters.get("customer_id"):
            self.customer(filters["customer_id"])
        rows, next_cursor = Repository(self.db, MODELS[kind], self.actor).page(filters, limit, cursor)
        return {"items": [serialize(row) for row in rows], "next_cursor": next_cursor}

    def get(self, kind, identity):
        return serialize(Repository(self.db, MODELS[kind], self.actor).get(identity))

    def sales_context(self, kind, identity):
        if self.actor.role != "sales":
            fail(403, "FORBIDDEN", "仅销售人员可访问个人工作空间")
        if kind not in MODELS:
            fail(404, "NOT_FOUND", "业务对象不存在或不可访问")
        record = Repository(self.db, MODELS[kind], self.actor).get(identity)
        customer = record if kind == "customers" else self.customer(record.customer_id)
        if record.archived_at or customer.archived_at:
            fail(404, "NOT_FOUND", "业务对象不存在或不可访问")
        field = {"customers": "name", "contacts": "name", "opportunities": "title", "tasks": "title", "activities": "type"}
        return {"customer_id": customer.id, "customer_name": customer.name, "kind": kind,
                "id": record.id, "label": getattr(record, field[kind])}

    def match_customer_name(self, name, limit=50):
        repo = Repository(self.db, Customer, self.actor)
        rows = self.db.scalars(repo.query().where(Customer.archived_at.is_(None), Customer.name == name)
                               .order_by(Customer.id).limit(limit + 1)).all()
        if len(rows) > limit:
            fail(409, "TOO_MANY_CUSTOMERS", "匹配客户较多，请从客户详情发起分析")
        return [{"id": row.id, "name": row.name, "industry": row.industry}
                for row in rows if row.name.casefold() == name.casefold()]

    def customer_activity_history(self, identity, limit):
        self.customer(identity)
        rows = Repository(self.db, Activity, self.actor).latest_for_customer(identity, "occurred_at", limit)
        return [serialize(row) for row in rows]

    def customer_opportunity_count(self, identity):
        self.customer(identity)
        return Repository(self.db, Opportunity, self.actor).customer_count(identity)

    def can_perform(self, kind, identity, writing):
        if not identity:
            return True
        obj = Repository(self.db, MODELS[kind], self.actor).get(identity)
        if not writing:
            return True
        if kind == "activities" and obj.created_by != self.actor.id:
            return False
        customer = obj if kind == "customers" else self.customer(obj.customer_id)
        return not obj.archived_at and not customer.archived_at

    def create(self, kind, data):
        return transaction(self.db, lambda: self._create(kind, data))

    def _create(self, kind, data, *, approval=None):
        payload = dict(data)
        if kind == "customers":
            payload["owner_id"] = payload.get("owner_id") or self.actor.id
            self.owner_for_customer(payload["owner_id"])
        else:
            customer = self.customer(payload["customer_id"], writing=True)
            if kind == "opportunities":
                payload["owner_id"] = payload.get("owner_id") or customer.owner_id
                self.access_user(payload["owner_id"], customer)
            if kind in ("activities", "tasks"):
                self.related(Opportunity, payload.get("opportunity_id"), customer.id)
                payload["created_by"] = self.actor.id
            if kind == "activities" and payload.get("type") == "visit":
                payload["status"] = "open"
            if kind == "tasks":
                self.related(Activity, payload.get("source_activity_id"), customer.id)
                self.access_user(payload["assignee_id"], customer)
                payload["origin"] = "ai" if approval else "manual"
                if approval:
                    payload.update(approval_id=approval.id, approval_item_id=approval.id)
        obj = MODELS[kind](**payload)
        self.db.add(obj)
        self.db.flush()
        self.audit(obj, "created", payload, approval=approval)
        return serialize(obj)

    def update(self, kind, identity, data, action="updated"):
        return transaction(self.db, lambda: self._update(kind, identity, data, action))

    def _update(self, kind, identity, data, action="updated", *, approval=None):
        payload = dict(data)
        obj = Repository(self.db, MODELS[kind], self.actor).get(identity)
        customer = self.customer(obj.id if kind == "customers" else obj.customer_id, writing=True)
        self.db.refresh(obj)
        if self.actor.role == "sales" and (
            kind == "opportunities" and obj.owner_id != self.actor.id or kind == "tasks" and obj.assignee_id != self.actor.id
        ):
            fail(404, "NOT_FOUND", "对象不存在或不可访问")
        if kind == "activities" and obj.created_by != self.actor.id:
            fail(403, "FORBIDDEN", "仅记录创建者可以修改或归档沟通记录")
        expected = payload.pop("version")
        if obj.version != expected:
            fail(409, "VERSION_CONFLICT", "数据已更新，请重新加载")
        if obj.archived_at:
            fail(409, "ARCHIVED", "对象已归档")
        reason = payload.pop("reason", None)
        transition = None
        if any(
            value is None
            and key
            not in {
                "industry",
                "summary",
                "title" if kind == "contacts" else "_",
                "email",
                "phone",
                "expected_close_date",
                "description",
                "notes",
            }
            for key, value in payload.items()
        ):
            fail(422, "VALIDATION_ERROR", "必填字段不得为 null")
        if kind == "customers" and "owner_id" in payload and payload["owner_id"] != obj.owner_id:
            if self.actor.role != "manager":
                fail(403, "FORBIDDEN", "仅主管可转交客户")
            self.owner_for_customer(payload["owner_id"])
            proposed = Customer(id=customer.id, owner_id=payload["owner_id"])
            for model, field in ((Opportunity, "owner_id"), (Task, "assignee_id")):
                for child in self.db.scalars(
                    select(model).where(model.customer_id == customer.id, model.archived_at.is_(None))
                ):
                    try:
                        self.access_user(getattr(child, field), proposed)
                    except DomainError:
                        fail(409, "OWNER_CONFLICT", "转交将使子对象负责人失去权限，请先调整分派")
        if kind == "opportunities":
            if "owner_id" in payload:
                self.access_user(payload["owner_id"], customer)
            if "stage" in payload:
                opportunity_transition(obj.stage, payload["stage"], self.actor.role, reason)
                transition = {"from": obj.stage, "to": payload["stage"]}
        if kind == "activities":
            if "type" in payload and (payload["type"] == "visit") != (obj.type == "visit"):
                fail(422, "INVALID_TRANSITION", "拜访计划与沟通记录不能互相转换")
            if "status" in payload:
                if obj.type != "visit":
                    fail(409, "INVALID_TRANSITION", "仅拜访计划支持执行状态")
                if payload["status"] == "done" and obj.status == "in_progress" and not payload.get("content"):
                    fail(422, "VALIDATION_ERROR", "完成拜访时请提交拜访结果或纪要")
                if "content" in payload and (obj.status != "in_progress" or payload["status"] != "done"):
                    fail(422, "VALIDATION_ERROR", "仅完成拜访时可在状态更新中提交纪要")
                task_transition(obj.status, payload["status"])
                transition = {"from": obj.status, "to": payload["status"]}
                if "content" in payload:
                    payload["visit_result"] = payload.pop("content")
        if kind == "tasks":
            if reason and (obj.status != "in_progress" or payload.get("status") != "done"):
                fail(422, "VALIDATION_ERROR", "完成反馈只能在完成任务时填写")
            if action == "updated" and obj.status in ("done", "cancelled"):
                fail(409, "INVALID_TRANSITION", "终态任务不可编辑，请另建任务")
            if "assignee_id" in payload:
                self.access_user(payload["assignee_id"], customer)
            if "status" in payload:
                task_transition(obj.status, payload["status"])
                transition = {"from": obj.status, "to": payload["status"]}
        if action == "archived":
            payload["archived_at"] = utcnow()
        for key, value in payload.items():
            setattr(obj, key, value)
        # Force a version increment even for no-op edits/status requests.
        obj.updated_at = utcnow()
        self.db.flush()
        self.audit(obj, action, payload, reason, transition, approval=approval)
        result = serialize(obj)
        if action == "archived":
            return {field: result[field] for field in ("id", "version", "archived_at")}
        return result

    def user_options(self, condition):
        users = self.db.execute(
            select(User.id, User.display_name)
            .where(User.is_active.is_(True), condition)
            .order_by(User.display_name, User.id)
        )
        return {"items": [{"id": user.id, "display_name": user.display_name} for user in users]}

    def owner_options(self):
        return self.user_options(owner_scope(self.actor))

    def assignable(self, identity):
        customer = self.customer(identity)
        if customer.archived_at:
            return {"items": []}
        condition = User.id == customer.owner_id
        if self.actor.role == "manager":
            condition = or_(condition, User.id == self.actor.id)
        return self.user_options(condition)


class UserService:
    def __init__(self, db, actor, request_id):
        admin(actor)
        self.db, self.actor, self.request_id = db, actor, request_id

    def validate_relationship_change(self, user, users, role, active, manager_id):
        if user.role == "admin" and (role != "admin" or not active):
            if not any(u.id != user.id and u.role == "admin" and u.is_active for u in users):
                fail(409, "LAST_ADMIN", "必须保留一名有效管理员")

        if (role != "manager" or not active) and any(u.manager_id == user.id for u in users):
            fail(409, "OWNERSHIP_CONFLICT", "请先调整直属成员的主管")

        if not active or role == "admin":
            owned = select(Customer.id).where(Customer.owner_id == user.id, Customer.archived_at.is_(None))
            if self.db.scalar(owned.limit(1)):
                fail(409, "OWNERSHIP_CONFLICT", "请先转移或归档负责客户")
            if self.has_active_assignment(user.id):
                fail(409, "OWNERSHIP_CONFLICT", "请先调整商机和任务分派")

        previous_manager = user.manager_id
        if previous_manager and (role != "sales" or manager_id != previous_manager):
            if self.has_active_assignment(previous_manager, customer_owner=user.id):
                fail(409, "OWNERSHIP_CONFLICT", "请先调整原主管负责的商机和任务")

    def has_active_assignment(self, assignee, customer_owner=None):
        for model, owner_col in ((Opportunity, Opportunity.owner_id), (Task, Task.assignee_id)):
            query = (
                select(model.id)
                .join(Customer, Customer.id == model.customer_id)
                .where(owner_col == assignee, model.archived_at.is_(None), Customer.archived_at.is_(None))
            )
            if customer_owner:
                query = query.where(Customer.owner_id == customer_owner)
            if self.db.scalar(query.limit(1)):
                return True
        return False

    def save(self, data, identity=None):
        def operation():
            # Serialize user administration to preserve last-admin and team invariants.
            users = list(
                self.db.scalars(
                    select(User).order_by(User.id).with_for_update().execution_options(populate_existing=True)
                )
            )
            payload = dict(data)
            obj = next((user for user in users if user.id == identity), None) if identity else User()
            if obj is None:
                fail(404, "NOT_FOUND", "用户不存在")
            if identity and payload.pop("version") != obj.version:
                fail(409, "VERSION_CONFLICT", "数据已更新，请重新加载")
            if any(value is None and key != "manager_id" for key, value in payload.items()):
                fail(422, "VALIDATION_ERROR", "必填字段不得为 null")
            role = payload.get("role", obj.role or "sales")
            active = payload.get("is_active", obj.is_active if identity else True)
            manager_id = payload.get("manager_id", obj.manager_id)
            if manager_id:
                manager = next((u for u in users if u.id == manager_id), None)
                if (
                    role != "sales"
                    or not manager
                    or manager.role != "manager"
                    or not manager.is_active
                    or manager.id == identity
                ):
                    fail(422, "INVALID_MANAGER", "仅销售可指定有效直属主管")
            grant_changed = identity and (role != obj.role or active != obj.is_active or manager_id != obj.manager_id)
            if grant_changed:
                self.validate_relationship_change(obj, users, role, active, manager_id)
            if "email" in payload:
                payload["email"] = payload["email"].strip().lower()
                if self.db.scalar(
                    select(User.id).where(User.email == payload["email"], User.id != identity if identity else True)
                ):
                    fail(409, "EMAIL_EXISTS", "邮箱已存在")
            sensitive = grant_changed or "password" in payload
            if "password" in payload:
                payload["password_hash"] = hasher.hash(payload.pop("password"))
            for key, value in payload.items():
                setattr(obj, key, value)
            if identity and sensitive:
                obj.session_version += 1
                for session in self.db.scalars(
                    select(AuthSession).where(AuthSession.user_id == identity, AuthSession.revoked_at.is_(None))
                ):
                    session.revoked_at = utcnow()
            obj.updated_at = utcnow()
            self.db.add(obj)
            self.db.flush()
            self.db.add(
                AuditLog(
                    actor_id=self.actor.id,
                    entity_type="users",
                    entity_id=obj.id,
                    action="updated" if identity else "created",
                    request_id=self.request_id,
                    changes={"fields": sorted(k for k in payload if k != "password_hash")},
                    outcome="success",
                )
            )
            return serialize(obj)

        return transaction(self.db, operation, unique_code="EMAIL_EXISTS")
