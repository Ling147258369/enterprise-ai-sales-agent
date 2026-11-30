"""Create the frozen Phase 3 schema on MySQL 8.0.37."""
import os

from alembic import op

revision = "0002_phase3"
down_revision = "0001_crm"
branch_labels = None
depends_on = None

DDL = (
    """CREATE TABLE documents (
    name VARCHAR(240) NOT NULL, 
    file_type VARCHAR(8) CHARACTER SET ascii COLLATE ascii_bin NOT NULL, 
    size_bytes INTEGER NOT NULL, 
    sha256 VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL, 
    uploaded_by CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL, 
    visibility VARCHAR(12) CHARACTER SET ascii COLLATE ascii_bin NOT NULL, 
    status VARCHAR(16) CHARACTER SET ascii COLLATE ascii_bin NOT NULL, 
    content_version INTEGER NOT NULL, 
    chunk_count INTEGER NOT NULL, 
    embedding_profile VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin, 
    embedding_model VARCHAR(200), 
    embedding_dimension INTEGER, 
    lease_until DATETIME(6), 
    error_code VARCHAR(40) CHARACTER SET ascii COLLATE ascii_bin, 
    error_message VARCHAR(240), 
    version INTEGER NOT NULL DEFAULT '1', 
    archived_at DATETIME(6), 
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL, 
    created_at DATETIME(6) NOT NULL, 
    updated_at DATETIME(6) NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_document_status CHECK (status IN ('uploaded','processing','ready','failed','archived','deleting')), 
    CONSTRAINT ck_document_visibility CHECK (visibility IN ('company','managers','admin')), 
    CONSTRAINT ck_documents_version CHECK (version > 0), 
    UNIQUE (sha256), 
    FOREIGN KEY(uploaded_by) REFERENCES users (id)
)CHARSET=utf8mb4 ENGINE=InnoDB COLLATE utf8mb4_0900_ai_ci""",
    """CREATE INDEX ix_document_retrieval ON documents (status, visibility, embedding_profile)""",
    """CREATE TABLE agent_runs (
    user_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL, 
    conversation_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL, 
    customer_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin, 
    intent VARCHAR(24) CHARACTER SET ascii COLLATE ascii_bin, 
    status VARCHAR(20) CHARACTER SET ascii COLLATE ascii_bin NOT NULL, 
    step VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin, 
    started_at DATETIME(6), 
    completed_at DATETIME(6), 
    result_expires_at DATETIME(6), 
    lease_until DATETIME(6), 
    model_name VARCHAR(200), 
    token_usage JSON, 
    duration_ms INTEGER, 
    model_duration_ms INTEGER, 
    error_code VARCHAR(40) CHARACTER SET ascii COLLATE ascii_bin, 
    error_message VARCHAR(240), 
    result JSON, 
    events JSON NOT NULL, 
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL, 
    created_at DATETIME(6) NOT NULL, 
    updated_at DATETIME(6) NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_agent_run_status CHECK (status IN ('pending','running','awaiting_customer','completed','failed','cancelled')), 
    FOREIGN KEY(user_id) REFERENCES users (id), 
    FOREIGN KEY(customer_id) REFERENCES customers (id)
)CHARSET=utf8mb4 ENGINE=InnoDB COLLATE utf8mb4_0900_ai_ci""",
    """CREATE INDEX ix_agent_result_expiration ON agent_runs (result_expires_at)""",
    """CREATE INDEX ix_agent_user_conversation ON agent_runs (user_id, conversation_id, created_at)""",
    """CREATE INDEX ix_agent_user_customer ON agent_runs (user_id, customer_id, created_at)""",
    """CREATE INDEX ix_agent_user_history ON agent_runs (user_id, created_at, id)""",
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
        raise RuntimeError("Online downgrade requires a disposable, explicitly selected CRM test schema")
    op.drop_table("agent_runs")
    op.drop_table("documents")
