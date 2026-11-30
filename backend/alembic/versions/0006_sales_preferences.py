"""Persist sales document and conversation preferences."""
import os

from alembic import op
from sqlalchemy import text

revision = "0006_sales_preferences"
down_revision = "0005_sales_goals"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE sales_preferences (
        user_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
        resource_kind VARCHAR(16) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
        resource_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
        state VARCHAR(12) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
        last_viewed_at DATETIME(6),
        PRIMARY KEY (user_id, resource_kind, resource_id),
        CONSTRAINT ck_sales_preference_state CHECK (
            (resource_kind='document' AND state IN ('normal','favorite')) OR
            (resource_kind='conversation' AND state IN ('normal','archived','deleted'))
        ),
        FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
    ) ENGINE=InnoDB CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci""")


def downgrade():
    connection = op.get_bind()
    if os.getenv("CRM_ALLOW_TEST_DOWNGRADE") != "1" or connection.engine.url.database != "sales_copilot_test":
        raise RuntimeError("Downgrade is allowed only on the isolated test schema")
    if connection.scalar(text("SELECT COUNT(*) FROM sales_preferences")):
        raise RuntimeError("Existing preferences must be retained")
    op.drop_table("sales_preferences")
