from sqlalchemy import select, or_, false
from app.models import User, Customer
from app.core.exceptions import fail


def crm_role(actor):
    if actor.role not in ("sales", "manager"):
        fail(403, "FORBIDDEN", "当前角色无 CRM 访问权限")


def owner_scope(actor):
    self_owned = User.id == actor.id
    if actor.role == "manager":
        return or_(self_owned, (User.manager_id == actor.id) & (User.role == "sales"))
    return self_owned if actor.role == "sales" else false()


def scope(actor):
    if actor.role == "sales":
        return Customer.owner_id == actor.id
    if actor.role == "manager":
        return or_(
            Customer.owner_id == actor.id,
            Customer.owner_id.in_(
                select(User.id).where(User.manager_id == actor.id, User.role == "sales", User.is_active.is_(True))
            ),
        )
    return false()


def admin(actor):
    if actor.role != "admin":
        fail(403, "FORBIDDEN", "仅管理员可管理用户")
