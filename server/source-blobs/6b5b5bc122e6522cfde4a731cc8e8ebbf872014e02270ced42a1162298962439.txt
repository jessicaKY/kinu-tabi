"""Separate pre-generated outfit previews from garment images used by live AI."""
from alembic import op

revision = '0012_catalog_previews'
down_revision = '0011_try_on'
branch_labels = depends_on = None


def upgrade():
    op.execute('ALTER TABLE kimonos ADD COLUMN outfit_preview_url text')


def downgrade():
    raise RuntimeError('Published catalog image references must be preserved.')
