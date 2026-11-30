import os

from alembic import context
from sqlalchemy import inspect
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.db import make_engine
from app.models import Base

BOOTSTRAP = "0001_crm"
CRM_TABLES = {
    "users", "customers", "contacts", "opportunities", "activities", "tasks", "audit_logs", "auth_sessions"
}
PHASE3_TABLES = CRM_TABLES | {"documents", "agent_runs"}
REVISION_TABLES = {
    BOOTSTRAP: CRM_TABLES,
    "0002_phase3": PHASE3_TABLES,
    "0003_phase4": PHASE3_TABLES | {"approvals", "workflow_checkpoints"},
    "0004_activity_progress": PHASE3_TABLES | {"approvals", "workflow_checkpoints"},
    "0005_sales_goals": PHASE3_TABLES | {"approvals", "workflow_checkpoints", "sales_goals"},
    "0006_sales_preferences": PHASE3_TABLES | {"approvals", "workflow_checkpoints", "sales_goals", "sales_preferences"},
}


def migrate():
    if context.is_offline_mode():
        context.configure(dialect_name="mysql", target_metadata=Base.metadata, literal_binds=True)
        with context.begin_transaction():
            context.run_migrations()
        return

    config = settings()
    override = os.environ.get("ALEMBIC_DATABASE_URL")
    url = override or config.migration_database_url
    name = "sales_copilot_test" if override else "sales_copilot"
    if not url:
        raise RuntimeError("Set MIGRATION_DATABASE_URL in the project .env or environment before running Alembic")
    try:
        parsed = make_url(url)
        if parsed.drivername != "mysql+pymysql" or parsed.database != name:
            raise ValueError()
    except (SQLAlchemyError, ValueError):
        raise RuntimeError("Migration URL must use mysql+pymysql and the expected schema") from None

    try:
        with make_engine(url).connect() as db:
            if db.exec_driver_sql("SELECT VERSION()").scalar() != config.mysql_expected_version:
                raise RuntimeError("Unexpected MySQL version; migration refused")
            inspector = inspect(db)
            names = set(inspector.get_table_names()) | set(inspector.get_view_names())
            if "alembic_version" in names:
                history = set(db.exec_driver_sql("SELECT version_num FROM alembic_version").scalars())
                version = next(iter(history)) if len(history) == 1 else None
                expected = REVISION_TABLES.get(version) if history else set()
                if expected is None or names != expected | {"alembic_version"}:
                    raise RuntimeError("Unrecognized or partial CRM migration; review the schema before retrying")
            elif names:
                raise RuntimeError("Refusing migration on a non-empty schema without CRM migration history")
            db.commit()
            context.configure(connection=db, target_metadata=Base.metadata, compare_type=True)
            with context.begin_transaction():
                context.run_migrations()
    except SQLAlchemyError as exc:
        errno = getattr(getattr(exc, "orig", None), "args", ())
        code = errno[0] if errno and isinstance(errno[0], int) else "unknown"
        raise RuntimeError(f"MySQL migration failed (server code {code}). Check access and partial DDL.") from None


migrate()
