"""Add durable approval workflows and approval-linked CRM writes."""
import os

from alembic import op

revision = "0003_phase4"
down_revision = "0002_phase3"
branch_labels = None
depends_on = None

DDL = (
    """CREATE TABLE approvals (
	run_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
	slot INTEGER NOT NULL,
	action_type VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
	customer_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
	target_resource_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
	expected_resource_version INTEGER NOT NULL,
	proposed_payload JSON NOT NULL,
	pending_payload JSON NOT NULL,
	approved_payload JSON,
	before_values JSON NOT NULL,
	proposal_reason TEXT NOT NULL,
	evidence_refs JSON NOT NULL,
	requested_by CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
	reviewer_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin,
	status VARCHAR(16) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
	rejection_reason TEXT,
	idempotency_key CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
	expires_at DATETIME(6) NOT NULL,
	reviewed_at DATETIME(6),
	reviewed_version INTEGER,
	executed_at DATETIME(6),
	execution_result JSON,
	version INTEGER NOT NULL DEFAULT '1',
	archived_at DATETIME(6),
	id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
	created_at DATETIME(6) NOT NULL,
	updated_at DATETIME(6) NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_approval_run_slot UNIQUE (run_id, slot),
	CONSTRAINT ck_approval_type CHECK (action_type IN ('create_followup_task','update_opportunity_stage','update_opportunity_notes','create_activity')),
	CONSTRAINT ck_approval_status CHECK (status IN ('pending','approved','rejected','executing','executed','failed','cancelled','expired')),
	CONSTRAINT ck_approvals_version CHECK (version > 0),
	FOREIGN KEY(run_id) REFERENCES agent_runs (id),
	FOREIGN KEY(customer_id) REFERENCES customers (id),
	FOREIGN KEY(requested_by) REFERENCES users (id),
	FOREIGN KEY(reviewer_id) REFERENCES users (id),
	UNIQUE (idempotency_key)
)CHARSET=utf8mb4 ENGINE=InnoDB COLLATE utf8mb4_0900_ai_ci""",
    """CREATE INDEX ix_approval_expiry ON approvals (status, expires_at)""",
    """CREATE INDEX ix_approval_requester_status ON approvals (requested_by, status, created_at, id)""",
    """CREATE TABLE workflow_checkpoints (
	id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
	snapshot JSON NOT NULL,
	created_at DATETIME(6) NOT NULL,
	updated_at DATETIME(6) NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(id) REFERENCES agent_runs (id)
)CHARSET=utf8mb4 ENGINE=InnoDB COLLATE utf8mb4_0900_ai_ci""",
)


def upgrade():
    for statement in DDL:
        op.execute(statement)
    op.execute("ALTER TABLE opportunities ADD COLUMN notes TEXT")
    op.execute("ALTER TABLE tasks ADD COLUMN priority VARCHAR(8) CHARACTER SET ascii COLLATE ascii_bin "
               "NOT NULL DEFAULT 'medium', ADD CONSTRAINT ck_task_priority CHECK (priority IN ('high','medium','low'))")
    op.execute("ALTER TABLE tasks DROP CHECK ck_phase2_manual, ADD CONSTRAINT ck_task_origin "
               "CHECK ((origin = 'manual' AND approval_id IS NULL AND approval_item_id IS NULL) OR "
               "(origin = 'ai' AND approval_id IS NOT NULL AND approval_item_id IS NOT NULL)), "
               "ADD CONSTRAINT fk_task_approval FOREIGN KEY (approval_id) REFERENCES approvals (id)")
    op.execute("ALTER TABLE agent_runs DROP CHECK ck_agent_run_status, ADD CONSTRAINT ck_agent_run_status "
               "CHECK (status IN ('pending','running','awaiting_customer','awaiting_approval',"
               "'completed','failed','cancelled'))")


def downgrade():
    context = op.get_context()
    if not context.as_sql and (
        context.connection.engine.url.database != "sales_copilot_test"
        or os.environ.get("CRM_ALLOW_TEST_DOWNGRADE") != "1"
    ):
        raise RuntimeError("Online downgrade requires a disposable, explicitly selected CRM test schema")
    if not context.as_sql:
        from sqlalchemy import text
        if context.connection.scalar(text("SELECT COUNT(*) FROM approvals")):
            raise RuntimeError("Downgrade requires an empty approvals table in the disposable test schema")
    op.execute("ALTER TABLE agent_runs DROP CHECK ck_agent_run_status, ADD CONSTRAINT ck_agent_run_status "
               "CHECK (status IN ('pending','running','awaiting_customer','completed','failed','cancelled'))")
    op.execute("ALTER TABLE tasks DROP FOREIGN KEY fk_task_approval, DROP CHECK ck_task_origin, "
               "ADD CONSTRAINT ck_phase2_manual "
               "CHECK (origin = 'manual' AND approval_id IS NULL AND approval_item_id IS NULL)")
    op.drop_column("opportunities", "notes")
    op.execute("ALTER TABLE tasks DROP CHECK ck_task_priority, DROP COLUMN priority")
    op.drop_table("workflow_checkpoints")
    op.drop_table("approvals")
