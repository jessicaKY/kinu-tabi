"""Approved per-kimono/per-belt catalog previews, separate from live AI images."""
from alembic import op

revision = '0015_outfit_combinations'
down_revision = '0014_mcp_try_on'
branch_labels = depends_on = None


def upgrade():
    op.execute("ALTER TABLE kimonos ADD COLUMN outfit_previews jsonb NOT NULL DEFAULT '[]' CHECK(jsonb_typeof(outfit_previews)='array')")


def downgrade():
    raise RuntimeError('Published outfit combination references must be preserved.')
