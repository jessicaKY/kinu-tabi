"""Pin selected outfit/belt reference without changing historical jobs."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
revision = '0018_selected_outfit_reference'
down_revision = '0017_merge_catalog_quota'
branch_labels = depends_on = None

def upgrade():
    op.add_column('jobs', sa.Column('product_reference', postgresql.JSONB(), nullable=True), schema='ai_try_on')

def downgrade():
    raise RuntimeError('Keep historical selected outfit references; roll back application code only.')
