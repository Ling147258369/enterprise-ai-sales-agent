import base64
import json
from datetime import datetime, timedelta
from uuid import UUID
from sqlalchemy import select, or_, and_, func
from app.db import utcnow
from app.models import Activity, Customer, Opportunity, Task
from app.core.permissions import scope
from app.core.exceptions import fail


def overdue_opportunity():
    today = (utcnow() + timedelta(hours=8)).date()
    return and_(Opportunity.stage.not_in(("won", "lost")), Opportunity.expected_close_date < today)


class Repository:
    def __init__(self, db, model, actor):
        self.db, self.model, self.actor = db, model, actor

    def query(self):
        model = self.model
        if model is Customer:
            return select(model).where(scope(self.actor))
        query = select(model).join(Customer, model.customer_id == Customer.id).where(scope(self.actor))
        if self.actor.role == "sales":
            owner = {Opportunity: Opportunity.owner_id, Activity: Activity.created_by, Task: Task.assignee_id}.get(model)
            if owner is not None:
                query = query.where(owner == self.actor.id)
        return query

    def get(self, identity):
        obj = self.db.scalar(self.query().where(self.model.id == identity))
        if obj is None:
            fail(404, "NOT_FOUND", "对象不存在或不可访问")
        return obj

    def page(self, filters, limit=20, cursor=None):
        model = self.model
        query = self.query().where(model.archived_at.is_(None))
        for key, value in filters.items():
            if value is None:
                continue
            if key == "q":
                field = Activity.content if model is Activity else model.title if hasattr(model, "title") else model.name
                query = query.where(field.contains(value, autoescape=True))
            elif key == "since":
                query = query.where(model.occurred_at >= value)
            elif key == "before":
                query = query.where(model.occurred_at < value)
            elif key == "due_before":
                query = query.where(model.due_at <= value)
            elif key == "due_from":
                query = query.where(model.due_at >= value)
            elif key == "expected_from":
                query = query.where(model.expected_close_date >= value)
            elif key == "expected_to":
                query = query.where(model.expected_close_date <= value)
            elif key == "pending":
                if value:
                    query = query.where(model.status.in_(("open", "in_progress")))
            elif key == "owner_id" and not hasattr(model, key):
                query = query.where(Customer.owner_id == value)
            elif key == "risk":
                if value:
                    query = query.where(overdue_opportunity())
            elif key == "min_amount":
                query = query.where(model.amount >= value)
            elif key == "max_amount":
                query = query.where(model.amount <= value)
            else:
                query = query.where(getattr(model, key) == value)
        if cursor is not None:
            try:
                if not 1 <= len(cursor) <= 256:
                    raise ValueError("invalid cursor size")
                stamp, identity = json.loads(base64.b64decode(cursor, altchars=b"-_", validate=True))
                stamp = datetime.fromisoformat(stamp)
                if stamp.tzinfo is not None or stamp.year < 1000 or str(UUID(identity)) != identity:
                    raise ValueError("invalid cursor values")
            except (ValueError, TypeError, AttributeError, OverflowError):
                fail(422, "VALIDATION_ERROR", "无效分页游标")
            query = query.where(or_(model.created_at < stamp, and_(model.created_at == stamp, model.id < identity)))
        items = list(self.db.scalars(query.order_by(model.created_at.desc(), model.id.desc()).limit(limit + 1)))
        next_cursor = None
        if len(items) > limit:
            last = items[limit - 1]
            next_cursor = base64.urlsafe_b64encode(json.dumps([last.created_at.isoformat(), last.id]).encode()).decode()
        return items[:limit], next_cursor

    def active_for_customer(self, customer_id):
        return self.query().where(self.model.customer_id == customer_id, self.model.archived_at.is_(None))

    def customer_count(self, customer_id):
        query = self.active_for_customer(customer_id).with_only_columns(func.count(), maintain_column_froms=True)
        return self.db.scalar(query)

    def latest_for_customer(self, customer_id, timestamp, limit):
        column = getattr(self.model, timestamp)
        return list(self.db.scalars(self.active_for_customer(customer_id).order_by(
            column.desc(), self.model.id.desc()).limit(limit)))
