from sqlalchemy import (
    Column,
    String,
    Integer,
    Boolean,
    Text,
    Date,
    Numeric,
    ForeignKey,
    ForeignKeyConstraint,
    UniqueConstraint,
    CheckConstraint,
    Index,
    JSON,
)
from sqlalchemy.dialects.mysql import CHAR, DATETIME, MEDIUMTEXT, VARCHAR
from sqlalchemy.orm import declarative_base, declared_attr
from uuid import uuid4
from app.db import utcnow

Base = declarative_base()
UUID = CHAR(36, charset="ascii", collation="ascii_bin")


def CODE(size):
    return VARCHAR(size, charset="ascii", collation="ascii_bin")


class Common:
    id = Column(UUID, primary_key=True, default=lambda: str(uuid4()))
    created_at = Column(DATETIME(fsp=6), nullable=False, default=utcnow)
    updated_at = Column(DATETIME(fsp=6), nullable=False, default=utcnow, onupdate=utcnow)


class Versioned(Common):
    version = Column(Integer, nullable=False, default=1, server_default="1")
    archived_at = Column(DATETIME(fsp=6))

    @declared_attr
    def __mapper_args__(cls):
        return {"version_id_col": cls.version}


OPTIONS = dict(mysql_engine="InnoDB", mysql_charset="utf8mb4", mysql_collate="utf8mb4_0900_ai_ci")


def checks(table, *items):
    return (*items, CheckConstraint("version > 0", name=f"ck_{table}_version"), OPTIONS)


class User(Versioned, Base):
    __tablename__ = "users"
    email = Column(VARCHAR(254, charset="utf8mb4", collation="utf8mb4_0900_as_ci"), nullable=False, unique=True)
    password_hash = Column(Text, nullable=False)
    display_name = Column(String(80), nullable=False)
    role = Column(CODE(20), nullable=False, default="sales", server_default="sales")
    manager_id = Column(UUID, ForeignKey("users.id", ondelete="RESTRICT", onupdate="RESTRICT"), index=True)
    is_active = Column(Boolean, nullable=False, default=True, server_default="1")
    session_version = Column(Integer, nullable=False, default=1, server_default="1")
    __table_args__ = checks(
        __tablename__,
        CheckConstraint("role IN ('sales','manager','admin')", name="ck_user_role"),
        CheckConstraint("is_active IN (0,1)", name="ck_user_active"),
        CheckConstraint("session_version > 0", name="ck_session_version"),
    )


class Customer(Versioned, Base):
    __tablename__ = "customers"
    name = Column(String(200), nullable=False, index=True)
    industry = Column(String(80))
    summary = Column(Text)
    owner_id = Column(UUID, ForeignKey("users.id", ondelete="RESTRICT", onupdate="RESTRICT"), nullable=False)
    __table_args__ = checks(__tablename__, Index("ix_customer_scope", "owner_id", "archived_at"))


class SalesGoal(Versioned, Base):
    __tablename__ = "sales_goals"
    manager_id = Column(UUID, ForeignKey("users.id"), nullable=False)
    member_id = Column(UUID, ForeignKey("users.id"), nullable=False)
    month = Column(Date, nullable=False)
    amount = Column(Numeric(18, 2), nullable=False)
    __table_args__ = checks(
        __tablename__,
        UniqueConstraint("manager_id", "member_id", "month", name="uq_sales_goal_scope_month"),
        CheckConstraint("amount >= 0", name="ck_sales_goal_amount"),
    )


class SalesPreference(Base):
    __tablename__ = "sales_preferences"
    user_id = Column(UUID, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    resource_kind = Column(CODE(16), primary_key=True)
    resource_id = Column(UUID, primary_key=True)
    state = Column(CODE(12), nullable=False)
    last_viewed_at = Column(DATETIME(fsp=6))
    __table_args__ = (
        CheckConstraint(
            "(resource_kind='document' AND state IN ('normal','favorite')) OR "
            "(resource_kind='conversation' AND state IN ('normal','archived','deleted'))",
            name="ck_sales_preference_state",
        ),
        OPTIONS,
    )


class Contact(Versioned, Base):
    __tablename__ = "contacts"
    customer_id = Column(
        UUID, ForeignKey("customers.id", ondelete="RESTRICT", onupdate="RESTRICT"), nullable=False, index=True
    )
    name = Column(String(100), nullable=False)
    title = Column(String(100))
    email = Column(String(254))
    phone = Column(String(40))
    __table_args__ = checks(__tablename__)


class Opportunity(Versioned, Base):
    __tablename__ = "opportunities"
    customer_id = Column(
        UUID, ForeignKey("customers.id", ondelete="RESTRICT", onupdate="RESTRICT"), nullable=False, index=True
    )
    owner_id = Column(UUID, ForeignKey("users.id", ondelete="RESTRICT", onupdate="RESTRICT"), nullable=False)
    title = Column(String(200), nullable=False)
    amount = Column(Numeric(18, 2), nullable=False, default=0, server_default="0.00")
    currency = Column(CHAR(3, charset="ascii", collation="ascii_bin"), nullable=False, default="CNY", server_default="CNY")
    stage = Column(CODE(24), nullable=False, default="needs_confirmed", server_default="needs_confirmed")
    expected_close_date = Column(Date)
    notes = Column(Text)
    __table_args__ = checks(
        __tablename__,
        UniqueConstraint("id", "customer_id", name="uq_opportunity_customer"),
        CheckConstraint("amount >= 0", name="ck_amount"),
        CheckConstraint("currency = 'CNY'", name="ck_currency"),
        CheckConstraint("stage IN ('needs_confirmed','solution','negotiation','won','lost')", name="ck_stage"),
        Index("ix_opportunity_owner_stage", "owner_id", "stage"),
    )


class Activity(Versioned, Base):
    __tablename__ = "activities"
    customer_id = Column(UUID, ForeignKey("customers.id", ondelete="RESTRICT", onupdate="RESTRICT"), nullable=False)
    opportunity_id = Column(UUID)
    created_by = Column(UUID, ForeignKey("users.id", ondelete="RESTRICT", onupdate="RESTRICT"), nullable=False)
    type = Column(CODE(20), nullable=False, default="meeting", server_default="meeting")
    content = Column(MEDIUMTEXT, nullable=False)
    occurred_at = Column(DATETIME(fsp=6), nullable=False)
    status = Column(CODE(20), nullable=False, default="done", server_default="done")
    visit_result = Column(MEDIUMTEXT)
    __table_args__ = checks(
        __tablename__,
        UniqueConstraint("id", "customer_id", name="uq_activity_customer"),
        ForeignKeyConstraint(
            ["opportunity_id", "customer_id"],
            ["opportunities.id", "opportunities.customer_id"],
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        CheckConstraint("type IN ('meeting','call','email','note','visit')", name="ck_activity_type"),
        CheckConstraint(
            "status IN ('open','in_progress','done','cancelled') AND (type = 'visit' OR status = 'done')",
            name="ck_activity_status",
        ),
        CheckConstraint("CHAR_LENGTH(content) BETWEEN 1 AND 30000", name="ck_content"),
        Index("ix_activity_history", "customer_id", occurred_at.desc()),
    )


class Task(Versioned, Base):
    __tablename__ = "tasks"
    customer_id = Column(
        UUID, ForeignKey("customers.id", ondelete="RESTRICT", onupdate="RESTRICT"), nullable=False, index=True
    )
    opportunity_id = Column(UUID)
    source_activity_id = Column(UUID)
    title = Column(String(200), nullable=False)
    description = Column(Text)
    assignee_id = Column(UUID, ForeignKey("users.id", ondelete="RESTRICT", onupdate="RESTRICT"), nullable=False)
    created_by = Column(UUID, ForeignKey("users.id", ondelete="RESTRICT", onupdate="RESTRICT"), nullable=False)
    due_at = Column(DATETIME(fsp=6), nullable=False)
    priority = Column(CODE(8), nullable=False, default="medium", server_default="medium")
    status = Column(CODE(20), nullable=False, default="open", server_default="open")
    origin = Column(CODE(16), nullable=False, default="manual", server_default="manual")
    approval_id = Column(UUID, ForeignKey("approvals.id", name="fk_task_approval"))
    approval_item_id = Column(UUID)
    __table_args__ = checks(
        __tablename__,
        ForeignKeyConstraint(
            ["opportunity_id", "customer_id"],
            ["opportunities.id", "opportunities.customer_id"],
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["source_activity_id", "customer_id"],
            ["activities.id", "activities.customer_id"],
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        CheckConstraint("status IN ('open','in_progress','done','cancelled')", name="ck_task_status"),
        CheckConstraint("priority IN ('high','medium','low')", name="ck_task_priority"),
        CheckConstraint(
            "(origin = 'manual' AND approval_id IS NULL AND approval_item_id IS NULL) OR "
            "(origin = 'ai' AND approval_id IS NOT NULL AND approval_item_id IS NOT NULL)",
            name="ck_task_origin",
        ),
        UniqueConstraint("approval_id", "approval_item_id", name="uq_task_approval_item"),
        Index("ix_task_inbox", "assignee_id", "archived_at", "status", "due_at"),
    )


class AuditLog(Common, Base):
    __tablename__ = "audit_logs"
    actor_id = Column(UUID, ForeignKey("users.id", ondelete="RESTRICT", onupdate="RESTRICT"))
    run_id = Column(UUID)
    approval_id = Column(UUID)
    entity_type = Column(String(40), nullable=False)
    entity_id = Column(UUID)
    action = Column(String(60), nullable=False)
    request_id = Column(UUID, nullable=False, index=True)
    changes = Column(JSON, nullable=False, default=dict)
    outcome = Column(CODE(20), nullable=False, default="success", server_default="success")
    __table_args__ = (
        CheckConstraint("outcome IN ('success','denied','failure')", name="ck_audit_outcome"),
        Index("ix_audit_entity", "entity_type", "entity_id"),
        OPTIONS,
    )


class AuthSession(Common, Base):
    __tablename__ = "auth_sessions"
    user_id = Column(UUID, ForeignKey("users.id", ondelete="RESTRICT", onupdate="RESTRICT"), nullable=False)
    token_hash = Column(CHAR(64, charset="ascii", collation="ascii_bin"), nullable=False, unique=True)
    csrf_hash = Column(CHAR(64, charset="ascii", collation="ascii_bin"), nullable=False)
    session_version = Column(Integer, nullable=False)
    expires_at = Column(DATETIME(fsp=6), nullable=False)
    revoked_at = Column(DATETIME(fsp=6))
    __table_args__ = (Index("ix_session_user_expiry", "user_id", "expires_at"), OPTIONS)


class KnowledgeDocument(Versioned, Base):
    __tablename__ = "documents"
    name = Column(String(240), nullable=False)
    file_type = Column(CODE(8), nullable=False)
    size_bytes = Column(Integer, nullable=False)
    sha256 = Column(CODE(64), nullable=False, unique=True)
    uploaded_by = Column(UUID, ForeignKey("users.id"), nullable=False)
    visibility = Column(CODE(12), nullable=False)
    status = Column(CODE(16), nullable=False)
    content_version = Column(Integer, nullable=False, default=0)
    chunk_count = Column(Integer, nullable=False, default=0)
    embedding_profile = Column(CODE(64))
    embedding_model = Column(String(200))
    embedding_dimension = Column(Integer)
    lease_until = Column(DATETIME(fsp=6))
    error_code = Column(CODE(40))
    error_message = Column(String(240))
    __table_args__ = checks(
        __tablename__,
        CheckConstraint("status IN ('uploaded','processing','ready','failed','archived','deleting')",
                        name="ck_document_status"),
        CheckConstraint("visibility IN ('company','managers','admin')", name="ck_document_visibility"),
        Index("ix_document_retrieval", "status", "visibility", "embedding_profile"),
    )


class AgentRun(Common, Base):
    __tablename__ = "agent_runs"
    user_id = Column(UUID, ForeignKey("users.id"), nullable=False)
    conversation_id = Column(UUID, nullable=False)
    customer_id = Column(UUID, ForeignKey("customers.id"))
    intent = Column(CODE(24))
    status = Column(CODE(20), nullable=False)
    step = Column(CODE(32))
    started_at = Column(DATETIME(fsp=6))
    completed_at = Column(DATETIME(fsp=6))
    result_expires_at = Column(DATETIME(fsp=6))
    lease_until = Column(DATETIME(fsp=6))
    model_name = Column(String(200))
    token_usage = Column(JSON)
    duration_ms = Column(Integer)
    model_duration_ms = Column(Integer)
    error_code = Column(CODE(40))
    error_message = Column(String(240))
    result = Column(JSON(none_as_null=True))
    events = Column(JSON, nullable=False)
    __table_args__ = (
        CheckConstraint("status IN ('pending','running','awaiting_customer','awaiting_approval',"
                        "'completed','failed','cancelled')",
                        name="ck_agent_run_status"),
        Index("ix_agent_user_history", "user_id", "created_at", "id"),
        Index("ix_agent_user_conversation", "user_id", "conversation_id", "created_at"),
        Index("ix_agent_user_customer", "user_id", "customer_id", "created_at"),
        Index("ix_agent_result_expiration", "result_expires_at"),
        OPTIONS,
    )


class Approval(Versioned, Base):
    __tablename__ = "approvals"
    run_id = Column(UUID, ForeignKey("agent_runs.id"), nullable=False)
    slot = Column(Integer, nullable=False)
    action_type = Column(CODE(32), nullable=False)
    customer_id = Column(UUID, ForeignKey("customers.id"), nullable=False)
    target_resource_id = Column(UUID, nullable=False)
    expected_resource_version = Column(Integer, nullable=False)
    proposed_payload = Column(JSON, nullable=False)
    pending_payload = Column(JSON, nullable=False)
    approved_payload = Column(JSON)
    before_values = Column(JSON, nullable=False)
    proposal_reason = Column(Text, nullable=False)
    evidence_refs = Column(JSON, nullable=False)
    requested_by = Column(UUID, ForeignKey("users.id"), nullable=False)
    reviewer_id = Column(UUID, ForeignKey("users.id"))
    status = Column(CODE(16), nullable=False)
    rejection_reason = Column(Text)
    idempotency_key = Column(UUID, nullable=False, unique=True)
    expires_at = Column(DATETIME(fsp=6), nullable=False)
    reviewed_at = Column(DATETIME(fsp=6))
    reviewed_version = Column(Integer)
    executed_at = Column(DATETIME(fsp=6))
    execution_result = Column(JSON)
    __table_args__ = checks(
        __tablename__,
        UniqueConstraint("run_id", "slot", name="uq_approval_run_slot"),
        CheckConstraint("action_type IN ('create_followup_task','update_opportunity_stage',"
                        "'update_opportunity_notes','create_activity')", name="ck_approval_type"),
        CheckConstraint("status IN ('pending','approved','rejected','executing','executed','failed',"
                        "'cancelled','expired')", name="ck_approval_status"),
        Index("ix_approval_requester_status", "requested_by", "status", "created_at", "id"),
        Index("ix_approval_expiry", "status", "expires_at"),
    )


class WorkflowCheckpoint(Common, Base):
    __tablename__ = "workflow_checkpoints"
    # The owning run ID is also the LangGraph thread ID.
    id = Column(UUID, ForeignKey("agent_runs.id"), primary_key=True)
    snapshot = Column(JSON, nullable=False)
    __table_args__ = (OPTIONS,)
