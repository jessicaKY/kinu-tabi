"""Trace edited results to their source and immutable reference."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
revision = '0019_image_edits'
down_revision = '0018_selected_outfit_reference'
branch_labels = depends_on = None

def upgrade():
    op.add_column('jobs', sa.Column('edit_reference', postgresql.JSONB(), nullable=True), schema='ai_try_on')

def downgrade():
    raise RuntimeError('Preserve edit provenance; roll back application only.')
