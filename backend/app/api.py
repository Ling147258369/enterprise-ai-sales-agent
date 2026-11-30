from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Optional
from uuid import UUID
from fastapi import APIRouter, Depends, Request, Response, Query
from sqlalchemy import func, select, text
from app import schemas as s
from app.auth import current_user, login, logout, csrf_for, COOKIE
from app.db import get_db, utcnow
from app.models import Activity, AuditLog, Customer, Opportunity, SalesGoal, Task, User
from app.core.permissions import admin, owner_scope
from app.core.exceptions import DomainError, fail
from app.services import CRMService, UserService, serialize, transaction
from app.repositories import Repository, overdue_opportunity

router = APIRouter(prefix="/api/v1")


def envelope(request, data):
    return {"data": data, "request_id": request.state.request_id}


@router.post("/auth/login")
def auth_login(payload: s.Login, request: Request, response: Response, db=Depends(get_db)):
    return envelope(request, login(payload, request, response, db))


@router.get("/auth/me")
def me(request: Request, actor=Depends(current_user)):
    return envelope(request, {**serialize(actor), "csrf_token": csrf_for(request.cookies[COOKIE])})


@router.post("/auth/logout")
def auth_logout(request: Request, response: Response, db=Depends(get_db), actor=Depends(current_user)):
    return envelope(request, logout(request, response, db, actor))


@router.post("/auth/permissions/check")
def permission_check(payload: s.PermissionCheck, request: Request, db=Depends(get_db), actor=Depends(current_user)):
    allowed = False
    if payload.action == "manage_users" or payload.entity_type == "users":
        allowed = actor.role == "admin" and payload.entity_type == "users"
        if allowed and payload.entity_id:
            allowed = db.get(User, str(payload.entity_id)) is not None
    elif actor.role != "admin":
        try:
            service = CRMService(db, actor, request.state.request_id)
            identity = str(payload.entity_id) if payload.entity_id else None
            allowed = service.can_perform(payload.entity_type, identity, payload.action == "write")
        except DomainError as exc:
            if exc.status != 404:
                raise
    return envelope(request, {"allowed": allowed})


@router.get("/users")
def list_users(
    request: Request,
    limit: int = Query(20, ge=1, le=100),
    cursor: Optional[str] = None,
    db=Depends(get_db),
    actor=Depends(current_user),
):
    admin(actor)

    # Same keyset cursor format as CRM; user data never contains hashes.
    class UserRepository(Repository):
        def query(self):
            return select(User)

    items, next_cursor = UserRepository(db, User, actor).page({}, limit, cursor)
    return envelope(request, {"items": [serialize(x) for x in items], "next_cursor": next_cursor})


@router.post("/users", status_code=201)
def create_user(payload: s.UserCreate, request: Request, db=Depends(get_db), actor=Depends(current_user)):
    return envelope(request, UserService(db, actor, request.state.request_id).save(s.values(payload)))


@router.patch("/users/{identity}")
def update_user(
    identity: UUID, payload: s.UserPatch, request: Request, db=Depends(get_db), actor=Depends(current_user)
):
    return envelope(request, UserService(db, actor, request.state.request_id).save(s.values(payload), str(identity)))


@router.get("/customers/{identity}/assignable-users")
def assignable(identity: UUID, request: Request, db=Depends(get_db), actor=Depends(current_user)):
    return envelope(request, CRMService(db, actor, request.state.request_id).assignable(str(identity)))


@router.get("/customers/owner-options")
def owner_options(request: Request, db=Depends(get_db), actor=Depends(current_user)):
    return envelope(request, CRMService(db, actor, request.state.request_id).owner_options())


@router.get("/management/summary")
def management_summary(request: Request, db=Depends(get_db), actor=Depends(current_user)):
    if actor.role != "manager":
        fail(403, "FORBIDDEN", "仅销售主管可访问经营数据")

    def active(model):
        return Repository(db, model, actor).query().where(
            model.archived_at.is_(None), Customer.archived_at.is_(None)
        )

    def grouped(query, *columns):
        return query.with_only_columns(*columns, maintain_column_froms=True).group_by(*columns[:-1])

    customers = dict(db.execute(grouped(active(Customer), Customer.owner_id, func.count())).all())
    industries = db.execute(grouped(active(Customer), Customer.owner_id, Customer.industry, func.count())).all()
    deals = db.execute(active(Opportunity).with_only_columns(
        Opportunity.owner_id, Opportunity.stage, func.count(), func.sum(Opportunity.amount),
        maintain_column_froms=True,
    ).group_by(Opportunity.owner_id, Opportunity.stage)).all()
    risks = dict(db.execute(grouped(
        active(Opportunity).where(overdue_opportunity()), Opportunity.owner_id, func.count()
    )).all())
    pending = active(Task).where(Task.status.in_(("open", "in_progress")))
    tasks = dict(db.execute(grouped(pending, Task.assignee_id, func.count())).all())
    overdue = dict(db.execute(grouped(
        pending.where(Task.due_at < utcnow()), Task.assignee_id, func.count()
    )).all())
    now = utcnow()
    shanghai = now + timedelta(hours=8)
    midnight = shanghai.replace(hour=0, minute=0, second=0, microsecond=0)
    monday = midnight - timedelta(days=midnight.weekday(), hours=8)
    activities = db.execute(grouped(active(Activity), Activity.created_by, Activity.status, func.count())).all()
    visits_this_week = dict(db.execute(grouped(
        active(Activity).where(
            Activity.type == "visit", Activity.occurred_at >= monday,
            Activity.occurred_at < monday + timedelta(days=7), Activity.status != "cancelled",
        ), Activity.created_by, func.count()
    )).all())
    return envelope(request, {
        "customers": customers,
        "industries": [{"owner_id": owner, "industry": industry, "count": count} for owner, industry, count in industries],
        "risks": risks,
        "deals": [
            {"owner_id": owner, "stage": stage, "count": count, "amount": format(amount, ".2f")}
            for owner, stage, count, amount in deals
        ],
        "pending": tasks,
        "overdue": overdue,
        "activities": [{"owner_id": owner, "status": status, "count": count} for owner, status, count in activities],
        "visits_this_week": visits_this_week,
    })


@router.get("/management/performance")
def management_performance(
    request: Request, start: date, end: date, db=Depends(get_db), actor=Depends(current_user),
):
    if actor.role != "manager":
        fail(403, "FORBIDDEN", "仅销售主管可访问经营数据")
    closed, _ = sales_results(db, actor, start, end)
    goals = db.scalars(select(SalesGoal).where(
        SalesGoal.manager_id == actor.id, SalesGoal.month >= start, SalesGoal.month < end,
        SalesGoal.archived_at.is_(None),
        SalesGoal.member_id.in_(select(User.id).where(User.is_active.is_(True), owner_scope(actor))),
    ).order_by(SalesGoal.month, SalesGoal.member_id)).all()
    return envelope(request, {"closed": closed, "goals": [serialize(row) for row in goals]})


def sales_results(db, actor, start, end):
    if not 2000 <= start.year or not 0 < (end - start).days <= 366:
        fail(422, "VALIDATION_ERROR", "日期范围须为 1 至 366 天")

    shanghai_offset = timedelta(hours=8)
    start_at = datetime.combine(start, time.min) - shanghai_offset
    end_at = datetime.combine(end, time.min) - shanghai_offset
    decisions = select(AuditLog.entity_id, func.max(AuditLog.created_at).label("decided_at")).where(
        AuditLog.entity_type == "opportunities",
        AuditLog.action == "stage_changed",
        AuditLog.changes["transition"]["to"].as_string().in_(("won", "lost")),
        AuditLog.changes["transition"]["from"].as_string().not_in(("won", "lost")),
    ).group_by(AuditLog.entity_id).subquery()
    decision_at = decisions.c.decided_at
    day = (func.date(func.datetime(decision_at, "+8 hours")) if db.bind.dialect.name == "sqlite"
           else func.date(func.timestampadd(text("HOUR"), 8, decision_at)))
    query = (Repository(db, Opportunity, actor).query()
        .join(decisions, Opportunity.id == decisions.c.entity_id).where(
            Customer.archived_at.is_(None), Opportunity.archived_at.is_(None),
            Opportunity.stage.in_(("won", "lost")), decision_at >= start_at, decision_at < end_at,
        ))
    closed = db.execute(query.with_only_columns(
            day, Opportunity.owner_id, Opportunity.stage, func.count(), func.sum(Opportunity.amount),
            maintain_column_froms=True,
        ).group_by(day, Opportunity.owner_id, Opportunity.stage)
        .order_by(day)).all()
    return [{"date": str(day), "owner_id": owner, "stage": stage, "count": count,
             "amount": format(amount, ".2f")} for day, owner, stage, count, amount in closed], query.order_by(decision_at.desc())


def require_sales(actor):
    if actor.role != "sales":
        fail(403, "FORBIDDEN", "仅销售人员可访问个人工作空间")


@router.get("/sales/performance")
def personal_performance(request: Request, start: date, end: date, db=Depends(get_db), actor=Depends(current_user)):
    require_sales(actor)
    closed, history = sales_results(db, actor, start, end)
    goals = db.scalars(select(SalesGoal).where(
        SalesGoal.manager_id == actor.manager_id, SalesGoal.member_id == actor.id,
        SalesGoal.month >= start, SalesGoal.month < end, SalesGoal.archived_at.is_(None),
    ).order_by(SalesGoal.month)).all()
    return envelope(request, {
        "closed": closed,
        "goals": [{"month": row.month, "amount": format(row.amount, ".2f")} for row in goals],
        "history": [serialize(row) for row in db.scalars(history.limit(20)).all()],
    })


@router.get("/sales/context/{kind}/{identity}")
def personal_context(kind: str, identity: UUID, request: Request, db=Depends(get_db), actor=Depends(current_user)):
    return envelope(request, CRMService(db, actor, request.state.request_id).sales_context(kind, str(identity)))


@router.get("/sales/summary")
def personal_summary(request: Request, db=Depends(get_db), actor=Depends(current_user)):
    require_sales(actor)
    now = utcnow()
    local = now + timedelta(hours=8)
    today = local.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(hours=8)
    tomorrow = today + timedelta(days=1)
    monday = today - timedelta(days=local.weekday())

    def active(model):
        return Repository(db, model, actor).query().where(model.archived_at.is_(None), Customer.archived_at.is_(None))

    def count(query):
        return db.scalar(query.with_only_columns(func.count(), maintain_column_froms=True))

    def recent(query, order):
        return [serialize(row) for row in db.scalars(query.order_by(order).limit(5)).all()]

    customers = active(Customer)
    tasks = active(Task)
    pending = tasks.where(Task.status.in_(("open", "in_progress")))
    today_tasks = pending.where(Task.due_at >= today, Task.due_at < tomorrow)
    overdue = pending.where(Task.due_at < now)
    activities = active(Activity)
    visits = activities.where(Activity.type == "visit")
    opportunities = active(Opportunity)
    deals = db.execute(opportunities.with_only_columns(
        Opportunity.stage, func.count(), func.sum(Opportunity.amount), maintain_column_froms=True,
    ).group_by(Opportunity.stage)).all()
    return envelope(request, {
        "customers": count(customers),
        "new_customers": count(customers.where(Customer.created_at >= today - timedelta(days=local.day - 1))),
        "industries": sorted(db.scalars(customers.with_only_columns(Customer.industry)
                                        .where(Customer.industry.is_not(None)).distinct()).all()),
        "deals": [{"stage": stage, "count": total, "amount": format(amount, ".2f")} for stage, total, amount in deals],
        "task_counts": {"today": count(today_tasks), "pending": count(pending), "overdue": count(overdue),
                        "in_progress": count(tasks.where(Task.status == "in_progress")),
                        "done": count(tasks.where(Task.status == "done"))},
        "visit_counts": {
            "week": count(visits.where(Activity.status != "cancelled", Activity.occurred_at >= monday,
                                       Activity.occurred_at < monday + timedelta(days=7))),
            "open": count(visits.where(Activity.status == "open")),
            "done": count(visits.where(Activity.status == "done")),
            "in_progress": count(visits.where(Activity.status == "in_progress")),
        },
        "today_tasks": recent(today_tasks, Task.due_at),
        "overdue_tasks": recent(overdue, Task.due_at),
        "upcoming_tasks": recent(pending.where(Task.due_at >= tomorrow), Task.due_at),
        "completed_tasks": recent(tasks.where(Task.status == "done"), Task.updated_at.desc()),
        "today_visits": recent(visits.where(Activity.status != "cancelled", Activity.occurred_at >= today,
                                            Activity.occurred_at < tomorrow), Activity.occurred_at),
        "recent_activities": recent(activities, Activity.updated_at.desc()),
        "recent_deals": recent(opportunities, Opportunity.created_at.desc()),
        "risk_deals": recent(opportunities.where(overdue_opportunity()), Opportunity.expected_close_date),
    })


@router.put("/management/goals/{member_id}/{month}")
def save_sales_goal(
    member_id: UUID, month: date, payload: s.SalesGoalPut, request: Request,
    db=Depends(get_db), actor=Depends(current_user),
):
    if actor.role != "manager":
        fail(403, "FORBIDDEN", "仅销售主管可设置销售目标")
    if month.day != 1 or month.year < 2000:
        fail(422, "VALIDATION_ERROR", "目标周期须为有效月份的第一天")
    crm = CRMService(db, actor, request.state.request_id)

    def save():
        crm.owner_for_customer(str(member_id))
        row = db.scalar(select(SalesGoal).where(
            SalesGoal.manager_id == actor.id, SalesGoal.member_id == str(member_id), SalesGoal.month == month,
        ).with_for_update())
        if payload.version != (row.version if row else 0):
            fail(409, "VERSION_CONFLICT", "目标已更新，请刷新后重试")
        action = "updated" if row else "created"
        if row is None:
            row = SalesGoal(manager_id=actor.id, member_id=str(member_id), month=month)
            db.add(row)
        row.amount = payload.amount
        row.updated_at = utcnow()
        db.flush()
        crm.audit(row, action, {"amount", "member_id", "month"})
        return serialize(row)

    return envelope(request, transaction(db, save))


def add_crm_routes(kind, create_schema, patch_schema):
    def listing(
        request: Request,
        limit: int = Query(20, ge=1, le=100),
        cursor: Optional[str] = Query(None, max_length=256),
        q: Optional[str] = Query(None, max_length=200),
        industry: Optional[str] = Query(None, max_length=80),
        customer_id: Optional[UUID] = None,
        owner_id: Optional[UUID] = None,
        stage: Optional[s.Stage] = None,
        status: Optional[s.Status] = None,
        type: Optional[s.Kind] = None,
        assignee_id: Optional[UUID] = None,
        created_by: Optional[UUID] = None,
        source_activity_id: Optional[UUID] = None,
        risk: Optional[bool] = None,
        min_amount: Optional[Decimal] = Query(None, ge=0, max_digits=18, decimal_places=2),
        max_amount: Optional[Decimal] = Query(None, ge=0, max_digits=18, decimal_places=2),
        since: Optional[s.Timestamp] = None,
        before: Optional[s.Timestamp] = None,
        due_before: Optional[s.Timestamp] = None,
        due_from: Optional[s.Timestamp] = None,
        expected_from: Optional[date] = None,
        expected_to: Optional[date] = None,
        pending: Optional[bool] = None,
        db=Depends(get_db),
        actor=Depends(current_user),
    ):
        raw = dict(
            q=q,
            industry=industry,
            customer_id=customer_id,
            owner_id=owner_id,
            stage=stage,
            status=status,
            type=type,
            assignee_id=assignee_id,
            created_by=created_by,
            source_activity_id=source_activity_id,
            risk=risk,
            min_amount=min_amount,
            max_amount=max_amount,
            since=since,
            before=before,
            due_before=due_before,
            due_from=due_from,
            expected_from=expected_from,
            expected_to=expected_to,
            pending=pending,
        )
        permitted = {
            "customers": {"q", "owner_id", "industry"},
            "contacts": {"customer_id", "owner_id"},
            "opportunities": {"customer_id", "stage", "owner_id", "q", "risk", "min_amount", "max_amount", "expected_from", "expected_to"},
            "activities": {"customer_id", "type", "since", "before", "created_by", "status", "q"},
            "tasks": {"customer_id", "assignee_id", "status", "due_before", "due_from", "source_activity_id", "pending", "q"},
        }[kind]
        service = CRMService(db, actor, request.state.request_id)
        defined = {k: v for k, v in raw.items() if v is not None}
        if set(request.query_params) - (permitted | {"limit", "cursor"}):
            fail(422, "VALIDATION_ERROR", "该接口不支持这些筛选条件")
        if min_amount is not None and max_amount is not None and min_amount > max_amount:
            fail(422, "VALIDATION_ERROR", "最低金额不能高于最高金额")
        filters = {}
        for key, value in defined.items():
            if isinstance(value, UUID):
                value = str(value)
            elif isinstance(value, datetime):
                value = value.astimezone(timezone.utc).replace(tzinfo=None)
            filters[key] = value
        return envelope(request, service.list(kind, filters, limit, cursor))

    def detail(identity: UUID, request: Request, db=Depends(get_db), actor=Depends(current_user)):
        return envelope(request, CRMService(db, actor, request.state.request_id).get(kind, str(identity)))

    def create(payload, request: Request, db=Depends(get_db), actor=Depends(current_user)):
        return envelope(request, CRMService(db, actor, request.state.request_id).create(kind, s.values(payload)))

    def update(identity: UUID, payload, request: Request, db=Depends(get_db), actor=Depends(current_user)):
        return envelope(
            request, CRMService(db, actor, request.state.request_id).update(kind, str(identity), s.values(payload))
        )

    def archive(identity: UUID, payload: s.Version, request: Request, db=Depends(get_db), actor=Depends(current_user)):
        return envelope(
            request,
            CRMService(db, actor, request.state.request_id).update(kind, str(identity), s.values(payload), "archived"),
        )

    create.__annotations__["payload"] = create_schema
    update.__annotations__["payload"] = patch_schema
    for suffix, method, endpoint in [
        ("", "GET", listing),
        ("/{identity}", "GET", detail),
        ("/{identity}", "PATCH", update),
        ("/{identity}", "DELETE", archive),
    ]:
        router.add_api_route("/" + kind + suffix, endpoint, methods=[method], name=kind + "_" + endpoint.__name__)
    if kind != "contacts":
        router.add_api_route("/" + kind, create, methods=["POST"], status_code=201, name=kind + "_create")


for kind, create, patch in [
    ("customers", s.CustomerCreate, s.CustomerPatch),
    ("contacts", s.ContactCreate, s.ContactPatch),
    ("opportunities", s.OpportunityCreate, s.OpportunityPatch),
    ("activities", s.ActivityCreate, s.ActivityPatch),
    ("tasks", s.TaskCreate, s.TaskPatch),
]:
    add_crm_routes(kind, create, patch)


@router.get("/customers/{identity}/contacts")
def customer_contacts(
    identity: UUID,
    request: Request,
    limit: int = Query(20, ge=1, le=100),
    cursor: Optional[str] = None,
    db=Depends(get_db),
    actor=Depends(current_user),
):
    return envelope(
        request,
        CRMService(db, actor, request.state.request_id).list("contacts", {"customer_id": str(identity)}, limit, cursor),
    )


@router.post("/customers/{identity}/contacts", status_code=201)
def create_contact(
    identity: UUID, payload: s.ContactCreate, request: Request, db=Depends(get_db), actor=Depends(current_user)
):
    return envelope(
        request,
        CRMService(db, actor, request.state.request_id).create(
            "contacts", {**s.values(payload), "customer_id": str(identity)}
        ),
    )


@router.patch("/opportunities/{identity}/stage")
def stage_change(
    identity: UUID, payload: s.StageChange, request: Request, db=Depends(get_db), actor=Depends(current_user)
):
    return envelope(
        request,
        CRMService(db, actor, request.state.request_id).update(
            "opportunities", str(identity), s.values(payload), "stage_changed"
        ),
    )


@router.patch("/tasks/{identity}/status")
def status_change(
    identity: UUID, payload: s.StatusChange, request: Request, db=Depends(get_db), actor=Depends(current_user)
):
    return envelope(
        request,
        CRMService(db, actor, request.state.request_id).update(
            "tasks", str(identity), s.values(payload), "status_changed"
        ),
    )


@router.patch("/activities/{identity}/status")
def activity_status_change(
    identity: UUID, payload: s.ActivityStatusChange, request: Request, db=Depends(get_db), actor=Depends(current_user)
):
    return envelope(
        request,
        CRMService(db, actor, request.state.request_id).update(
            "activities", str(identity), s.values(payload), "status_changed"
        ),
    )


@router.get("/activities/{identity}/timeline")
def activity_timeline(identity: UUID, request: Request, db=Depends(get_db), actor=Depends(current_user)):
    return record_timeline("activities", identity, request, db, actor)


@router.get("/tasks/{identity}/timeline")
def task_timeline(identity: UUID, request: Request, db=Depends(get_db), actor=Depends(current_user)):
    return record_timeline("tasks", identity, request, db, actor)


@router.get("/opportunities/{identity}/timeline")
def opportunity_timeline(identity: UUID, request: Request, db=Depends(get_db), actor=Depends(current_user)):
    return record_timeline("opportunities", identity, request, db, actor)


def record_timeline(kind, identity, request, db, actor):
    crm = CRMService(db, actor, request.state.request_id)
    crm.get(kind, str(identity))
    records = db.scalars(select(AuditLog).where(
        AuditLog.entity_type == kind, AuditLog.entity_id == str(identity), AuditLog.outcome == "success",
    ).order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(30)).all()
    return envelope(request, {"items": [{
        "id": row.id, "action": row.action, "actor_id": row.actor_id,
        "created_at": row.created_at.replace(tzinfo=timezone.utc).isoformat(),
        "transition": (row.changes or {}).get("transition"),
        "reason": (row.changes or {}).get("reason"),
    } for row in records]})
