"""Keep verified capture state independently of cancellation and refund state."""
from alembic import op
revision='0009_capture_projection'
down_revision='0008_member_profiles'
branch_labels=depends_on=None

def upgrade():
    op.execute("ALTER TABLE payment_orders ADD COLUMN capture_status text NOT NULL DEFAULT 'UNKNOWN' CHECK(capture_status IN ('UNKNOWN','AUTHORIZED','CAPTURED','VOIDED'))")
    op.execute("UPDATE payment_orders SET capture_status=CASE WHEN payment_status='PAID' THEN 'CAPTURED' WHEN payment_status='AUTHORIZED' THEN 'AUTHORIZED' WHEN payment_status='VOIDED' THEN 'VOIDED' ELSE 'UNKNOWN' END")

def downgrade():
    raise RuntimeError('Verified capture history must be preserved.')
