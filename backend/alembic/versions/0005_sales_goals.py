"""Store manager-scoped monthly sales goals."""
import os

from alembic import op
from sqlalchemy import text

revision = "0005_sales_goals"
down_revision = "0004_activity_progress"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """CREATE TABLE sales_goals (
            id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL PRIMARY KEY,
            manager_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
            member_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
            month DATE NOT NULL,
            amount DECIMAL(18,2) NOT NULL,
            version INTEGER NOT NULL DEFAULT 1,
            archived_at DATETIME(6),
            created_at DATETIME(6) NOT NULL,
            updated_at DATETIME(6) NOT NULL,
            CONSTRAINT uq_sales_goal_scope_month UNIQUE (manager_id, member_id, month),
            CONSTRAINT ck_sales_goals_version CHECK (version > 0),
            CONSTRAINT ck_sales_goal_amount CHECK (amount >= 0),
            FOREIGN KEY (manager_id) REFERENCES users (id),
            FOREIGN KEY (member_id) REFERENCES users (id)
        ) ENGINE=InnoDB CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci"""
    )


def downgrade():
    connection = op.get_bind()
    if os.getenv("CRM_ALLOW_TEST_DOWNGRADE") != "1" or connection.engine.url.database != "sales_copilot_test":
        raise RuntimeError("Downgrade is allowed only on the isolated test schema")
    if connection.scalar(text("SELECT COUNT(*) FROM sales_goals")):
        raise RuntimeError("Existing goals must be retained")
    op.drop_table("sales_goals")
