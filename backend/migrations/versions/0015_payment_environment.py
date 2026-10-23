"""Pin payment environment per order; historical orders remain Sandbox."""
from alembic import op

revision = '0015_payment_environment'
down_revision = '0014_mcp_try_on'
branch_labels = depends_on = None


def upgrade():
    op.execute("ALTER TABLE payment_orders ADD COLUMN payment_environment text NOT NULL DEFAULT 'sandbox' CHECK(payment_environment IN ('sandbox','production'))")


def downgrade():
    raise RuntimeError('Preserve each financial order environment; no destructive downgrade.')
