"""Create the Phase 2 CRM schema on MySQL 8.0.37.

The DDL is frozen here so future model edits cannot change this revision.
"""
import os

from alembic import op

revision = "0001_crm"
down_revision = None
branch_labels = None
depends_on = None

DDL = (
    """CREATE TABLE users (
    email VARCHAR(254) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_as_ci NOT NULL,
    password_hash TEXT NOT NULL,
    display_name VARCHAR(80) NOT NULL,
    `role` VARCHAR(20) CHARACTER SET ascii COLLATE ascii_bin NOT NULL DEFAULT 'sales',
    manager_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    is_active BOOL NOT NULL DEFAULT '1',
    session_version INTEGER NOT NULL DEFAULT '1',
    version INTEGER NOT NULL DEFAULT '1',
    archived_at DATETIME(6),
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    created_at DATETIME(6) NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_user_role CHECK (role IN ('sales','manager','admin')),
    CONSTRAINT ck_user_active CHECK (is_active IN (0,1)),
    CONSTRAINT ck_session_version CHECK (session_version > 0),
    CONSTRAINT ck_users_version CHECK (version > 0),
    UNIQUE (email),
    FOREIGN KEY(manager_id) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci""",
    """CREATE INDEX ix_users_manager_id ON users (manager_id)""",
    """CREATE TABLE audit_logs (
    actor_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    run_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    approval_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    entity_type VARCHAR(40) NOT NULL,
    entity_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    action VARCHAR(60) NOT NULL,
    request_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    changes JSON NOT NULL,
    outcome VARCHAR(20) CHARACTER SET ascii COLLATE ascii_bin NOT NULL DEFAULT 'success',
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    created_at DATETIME(6) NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_audit_outcome CHECK (outcome IN ('success','denied','failure')),
    FOREIGN KEY(actor_id) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci""",
    """CREATE INDEX ix_audit_entity ON audit_logs (entity_type, entity_id)""",
    """CREATE INDEX ix_audit_logs_request_id ON audit_logs (request_id)""",
    """CREATE TABLE auth_sessions (
    user_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    token_hash CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    csrf_hash CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    session_version INTEGER NOT NULL,
    expires_at DATETIME(6) NOT NULL,
    revoked_at DATETIME(6),
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    created_at DATETIME(6) NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    UNIQUE (token_hash)
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci""",
    """CREATE INDEX ix_session_user_expiry ON auth_sessions (user_id, expires_at)""",
    """CREATE TABLE customers (
    name VARCHAR(200) NOT NULL,
    industry VARCHAR(80),
    summary TEXT,
    owner_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    version INTEGER NOT NULL DEFAULT '1',
    archived_at DATETIME(6),
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    created_at DATETIME(6) NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_customers_version CHECK (version > 0),
    FOREIGN KEY(owner_id) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci""",
    """CREATE INDEX ix_customer_scope ON customers (owner_id, archived_at)""",
    """CREATE INDEX ix_customers_name ON customers (name)""",
    """CREATE TABLE contacts (
    customer_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    name VARCHAR(100) NOT NULL,
    title VARCHAR(100),
    email VARCHAR(254),
    phone VARCHAR(40),
    version INTEGER NOT NULL DEFAULT '1',
    archived_at DATETIME(6),
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    created_at DATETIME(6) NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_contacts_version CHECK (version > 0),
    FOREIGN KEY(customer_id) REFERENCES customers (id) ON DELETE RESTRICT ON UPDATE RESTRICT
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci""",
    """CREATE INDEX ix_contacts_customer_id ON contacts (customer_id)""",
    """CREATE TABLE opportunities (
    customer_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    owner_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    title VARCHAR(200) NOT NULL,
    amount NUMERIC(18, 2) NOT NULL DEFAULT '0.00',
    currency CHAR(3) CHARACTER SET ascii COLLATE ascii_bin NOT NULL DEFAULT 'CNY',
    stage VARCHAR(24) CHARACTER SET ascii COLLATE ascii_bin NOT NULL DEFAULT 'needs_confirmed',
    expected_close_date DATE,
    version INTEGER NOT NULL DEFAULT '1',
    archived_at DATETIME(6),
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    created_at DATETIME(6) NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT uq_opportunity_customer UNIQUE (id, customer_id),
    CONSTRAINT ck_amount CHECK (amount >= 0),
    CONSTRAINT ck_currency CHECK (currency = 'CNY'),
    CONSTRAINT ck_stage CHECK (stage IN ('needs_confirmed','solution','negotiation','won','lost')),
    CONSTRAINT ck_opportunities_version CHECK (version > 0),
    FOREIGN KEY(customer_id) REFERENCES customers (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    FOREIGN KEY(owner_id) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci""",
    """CREATE INDEX ix_opportunities_customer_id ON opportunities (customer_id)""",
    """CREATE INDEX ix_opportunity_owner_stage ON opportunities (owner_id, stage)""",
    """CREATE TABLE activities (
    customer_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    opportunity_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    created_by CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    type VARCHAR(20) CHARACTER SET ascii COLLATE ascii_bin NOT NULL DEFAULT 'meeting',
    content MEDIUMTEXT NOT NULL,
    occurred_at DATETIME(6) NOT NULL,
    version INTEGER NOT NULL DEFAULT '1',
    archived_at DATETIME(6),
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    created_at DATETIME(6) NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT uq_activity_customer UNIQUE (id, customer_id),
    FOREIGN KEY(opportunity_id, customer_id) REFERENCES opportunities (id, customer_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT ck_activity_type CHECK (type IN ('meeting','call','email','note')),
    CONSTRAINT ck_content CHECK (CHAR_LENGTH(content) BETWEEN 1 AND 30000),
    CONSTRAINT ck_activities_version CHECK (version > 0),
    FOREIGN KEY(customer_id) REFERENCES customers (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    FOREIGN KEY(created_by) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci""",
    """CREATE INDEX ix_activity_history ON activities (customer_id, occurred_at DESC)""",
    """CREATE TABLE tasks (
    customer_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    opportunity_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    source_activity_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    title VARCHAR(200) NOT NULL,
    description TEXT,
    assignee_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    created_by CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    due_at DATETIME(6) NOT NULL,
    status VARCHAR(20) CHARACTER SET ascii COLLATE ascii_bin NOT NULL DEFAULT 'open',
    origin VARCHAR(16) CHARACTER SET ascii COLLATE ascii_bin NOT NULL DEFAULT 'manual',
    approval_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    approval_item_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
    version INTEGER NOT NULL DEFAULT '1',
    archived_at DATETIME(6),
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    created_at DATETIME(6) NOT NULL,
    updated_at DATETIME(6) NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(opportunity_id, customer_id) REFERENCES opportunities (id, customer_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    FOREIGN KEY(source_activity_id, customer_id) REFERENCES activities (id, customer_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    CONSTRAINT ck_task_status CHECK (status IN ('open','in_progress','done','cancelled')),
    CONSTRAINT ck_phase2_manual CHECK (origin = 'manual' AND approval_id IS NULL AND approval_item_id IS NULL),
    CONSTRAINT uq_task_approval_item UNIQUE (approval_id, approval_item_id),
    CONSTRAINT ck_tasks_version CHECK (version > 0),
    FOREIGN KEY(customer_id) REFERENCES customers (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    FOREIGN KEY(assignee_id) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    FOREIGN KEY(created_by) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci""",
    """CREATE INDEX ix_task_inbox ON tasks (assignee_id, archived_at, status, due_at)""",
    """CREATE INDEX ix_tasks_customer_id ON tasks (customer_id)""",
)


def upgrade():
    for statement in DDL:
        op.execute(statement)


def downgrade():
    context = op.get_context()
    if not context.as_sql and (
        context.connection.engine.url.database != "sales_copilot_test"
        or os.environ.get("CRM_ALLOW_TEST_DOWNGRADE") != "1"
    ):
        raise RuntimeError("Online downgrade requires an explicitly selected disposable CRM test schema")
    for table in ("audit_logs", "auth_sessions", "tasks", "activities", "opportunities", "contacts", "customers", "users"):
        op.drop_table(table)
