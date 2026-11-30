from datetime import datetime
from secrets import token_urlsafe
from threading import Barrier
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from sqlalchemy import delete, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.cli import seed_demo
from app.core.exceptions import DomainError
from app.core.security import hasher
from app.models import Activity, AuditLog, Customer, Opportunity, Task, User
from app.services import CRMService

pytestmark = pytest.mark.mysql


def add_user(db):
    user = User(email=f"{uuid4().hex}@example.com", display_name="测试销售",
                role="sales", password_hash=hasher.hash(token_urlsafe(24)))
    db.add(user)
    db.flush()
    return user


@pytest.fixture
def mysql_transaction(mysql_engine):
    with mysql_engine.connect() as connection:
        outer = connection.begin()
        try:
            with Session(connection, join_transaction_mode="create_savepoint") as db:
                yield db
        finally:
            outer.rollback()


def test_migration_uses_mysql_production_types_and_constraints(mysql_engine):
    with mysql_engine.connect() as connection:
        version, zone, isolation = connection.exec_driver_sql(
            "SELECT VERSION(), @@session.time_zone, @@transaction_isolation"
        ).one()
        assert (version, zone, isolation) == ("8.0.37", "+00:00", "READ-COMMITTED")
        assert connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() == "0006_sales_preferences"
        tables = set(inspect(connection).get_table_names())
        assert tables == {
            "alembic_version", "users", "customers", "contacts", "opportunities",
            "activities", "tasks", "audit_logs", "auth_sessions", "documents", "agent_runs",
            "approvals", "workflow_checkpoints", "sales_goals", "sales_preferences",
        }
        metadata = connection.exec_driver_sql(
            "SELECT TABLE_NAME, ENGINE, TABLE_COLLATION FROM information_schema.TABLES "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME != 'alembic_version'"
        ).all()
        assert all((engine, collation) == ("InnoDB", "utf8mb4_0900_ai_ci") for _, engine, collation in metadata)
        details = connection.exec_driver_sql(
            "SELECT TABLE_NAME, COLUMN_NAME, COLUMN_TYPE, COLLATION_NAME "
            "FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND "
            "((TABLE_NAME='users' AND COLUMN_NAME IN ('id', 'email')) OR "
            " (TABLE_NAME='opportunities' AND COLUMN_NAME='amount') OR "
            " (TABLE_NAME='tasks' AND COLUMN_NAME='due_at') OR "
            " (TABLE_NAME='audit_logs' AND COLUMN_NAME='changes'))"
        ).all()
        assert {(table, column): (kind.lower(), collation) for table, column, kind, collation in details} == {
            ("users", "id"): ("char(36)", "ascii_bin"),
            ("users", "email"): ("varchar(254)", "utf8mb4_0900_as_ci"),
            ("opportunities", "amount"): ("decimal(18,2)", None),
            ("tasks", "due_at"): ("datetime(6)", None),
            ("audit_logs", "changes"): ("json", None),
        }
        fks = inspect(connection).get_foreign_keys("tasks")
        assert {(tuple(key["constrained_columns"]), key["referred_table"]) for key in fks} >= {
            (("customer_id",), "customers"),
            (("opportunity_id", "customer_id"), "opportunities"),
            (("source_activity_id", "customer_id"), "activities"),
            (("approval_id",), "approvals"),
        }


def test_mysql_foreign_keys_case_insensitive_email_and_rollback(mysql_transaction):
    db = mysql_transaction
    owner = add_user(db)
    first, second = (Customer(name="Phase 2 集成测试客户", owner_id=owner.id) for _ in range(2))
    db.add_all([first, second])
    db.flush()
    deal = Opportunity(customer_id=first.id, owner_id=owner.id, title="测试机会")
    db.add(deal)
    db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(User(email=owner.email.upper(), password_hash=owner.password_hash, display_name="重复邮箱"))
        db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(Customer(name="未知负责人", owner_id=str(uuid4())))
        db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(Activity(customer_id=second.id, opportunity_id=deal.id, created_by=owner.id,
                        content="同客户约束", occurred_at=datetime(2026, 11, 23)))
        db.flush()
    assert db.scalar(select(Activity.id).where(Activity.opportunity_id == deal.id)) is None

    with pytest.raises(IntegrityError), db.begin_nested():
        activity = Activity(customer_id=first.id, opportunity_id=deal.id, created_by=owner.id, content="来源",
                            occurred_at=datetime(2026, 11, 23))
        db.add(activity)
        db.flush()
        db.add(Task(customer_id=second.id, source_activity_id=activity.id, assignee_id=owner.id,
                    created_by=owner.id, title="错误来源客户", due_at=datetime(2026, 11, 23)))
        db.flush()
    assert db.scalar(select(Activity.id).where(Activity.opportunity_id == deal.id)) is None


def test_business_write_rolls_back_when_audit_insert_fails(mysql_transaction):
    db = mysql_transaction
    owner_id = add_user(db).id
    db.commit()
    owner = db.get(User, owner_id)
    name = f"审计回滚-{uuid4().hex}"
    # Invalid request_id reaches the actual NOT NULL constraint when committing audit data.
    with pytest.raises(DomainError):
        CRMService(db, owner, None).create("customers", {"name": name})
    assert db.scalar(select(Customer.id).where(Customer.name == name)) is None
    assert db.scalar(select(AuditLog.id).where(AuditLog.actor_id == owner_id)) is None


def test_mysql_demo_seed_is_idempotent(mysql_transaction):
    db = mysql_transaction
    seed_demo(db, token_urlsafe(24))
    assert not seed_demo(db, token_urlsafe(24))
    users = db.scalars(select(User).where(User.email.like("%@sales-copilot.example.com"))).all()
    role_counts = {role: sum(user.role == role for user in users) for role in ("admin", "manager", "sales")}
    assert role_counts["admin"] >= 1 and role_counts["manager"] >= 1 and role_counts["sales"] >= 2
    same_name = db.scalars(select(Customer).where(Customer.name == "华星科技", Customer.owner_id.in_(
        [user.id for user in users]
    ))).all()
    assert len({row.id for row in same_name}) >= 2
    assert len({row.owner_id for row in same_name}) >= 2


def test_mysql_concurrent_version_conflict(mysql_engine):
    # These two transactions need committed rows visible from separate MySQL connections.
    with Session(mysql_engine) as db, db.begin():
        owner = add_user(db)
        customer = Customer(name=f"并发-{uuid4().hex}", owner_id=owner.id)
        db.add(customer)
        db.flush()
        owner_id, customer_id = owner.id, customer.id

    barrier = Barrier(2)

    def update(label):
        with Session(mysql_engine) as db:
            customer = db.get(Customer, customer_id)
            assert customer.version == 1
            customer.summary = label
            barrier.wait(timeout=10)
            try:
                db.commit()
                return label
            except StaleDataError:
                return None

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = tuple(pool.map(update, ("第一个事务", "第二个事务")))
        assert results.count(None) == 1
        with Session(mysql_engine) as db:
            customer = db.get(Customer, customer_id)
            assert customer.version == 2
            assert customer.summary == next(label for label in results if label is not None)
    finally:
        # Restrict cleanup to the UUIDs generated and committed by this test.
        with mysql_engine.begin() as db:
            db.execute(delete(Customer).where(Customer.id == customer_id, Customer.owner_id == owner_id))
            db.execute(delete(User).where(User.id == owner_id))

