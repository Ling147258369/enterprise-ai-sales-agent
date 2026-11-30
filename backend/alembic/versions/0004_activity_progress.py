"""Track visit execution on the shared activity record."""
import os

from alembic import op
from sqlalchemy import text

revision = "0004_activity_progress"
down_revision = "0003_phase4"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        "ALTER TABLE activities DROP CHECK ck_activity_type, "
        "ADD CONSTRAINT ck_activity_type CHECK (type IN ('meeting','call','email','note','visit')), "
        "ADD COLUMN status VARCHAR(20) CHARACTER SET ascii COLLATE ascii_bin NOT NULL DEFAULT 'done', "
        "ADD COLUMN visit_result MEDIUMTEXT, "
        "ADD CONSTRAINT ck_activity_status "
        "CHECK (status IN ('open','in_progress','done','cancelled') AND (type = 'visit' OR status = 'done'))"
    )


def downgrade():
    connection = op.get_bind()
    if os.getenv("CRM_ALLOW_TEST_DOWNGRADE") != "1" or connection.engine.url.database != "sales_copilot_test":
        raise RuntimeError("Downgrade is allowed only on the isolated test schema")
    if connection.scalar(text("SELECT COUNT(*) FROM activities WHERE type = 'visit'")):
        raise RuntimeError("Visit records must be retained; downgrade would lose their execution state")
    op.execute(
        "ALTER TABLE activities DROP CHECK ck_activity_status, DROP CHECK ck_activity_type, "
        "DROP COLUMN status, DROP COLUMN visit_result, "
        "ADD CONSTRAINT ck_activity_type CHECK (type IN ('meeting','call','email','note'))"
    )
