"""Reserve website quota, charge saved images, release definite failures."""
from alembic import op
revision='0016_website_quota'
down_revision='0015_payment_environment'
branch_labels=depends_on=None

def upgrade():
    op.execute('ALTER TABLE ai_try_on.daily_usage ADD COLUMN reserved integer NOT NULL DEFAULT 0')
    op.execute('ALTER TABLE ai_try_on.daily_usage ADD CONSTRAINT website_reserved_limit CHECK(reserved>=0 AND used+reserved<=5)')
    op.execute("ALTER TABLE ai_try_on.jobs ADD COLUMN quota_state text NOT NULL DEFAULT 'LEGACY' CHECK(quota_state IN ('LEGACY','RESERVED','CHARGED','RELEASED'))")
    op.execute('ALTER TABLE ai_try_on.jobs ADD COLUMN quota_date date')
    op.execute("ALTER TABLE ai_try_on.jobs ADD CONSTRAINT website_quota_date CHECK(quota_state='LEGACY' OR (source='WEBSITE' AND quota_date IS NOT NULL))")

def downgrade():
    raise RuntimeError('Usage history must not be discarded.')
