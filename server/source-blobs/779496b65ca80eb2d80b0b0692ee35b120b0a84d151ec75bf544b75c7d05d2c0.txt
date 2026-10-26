"""Store actual bank capture amount; pre-capture partial refunds may reduce capture."""
from alembic import op
revision='0010_captured_amount'
down_revision='0009_capture_projection'
branch_labels=depends_on=None

def upgrade():
    op.execute('ALTER TABLE payment_orders ADD COLUMN captured_amount integer CHECK(captured_amount>=0 AND captured_amount<=total)')
    op.execute("UPDATE payment_orders SET captured_amount=CASE WHEN payment_status='PAID' THEN total WHEN capture_status IN ('AUTHORIZED','VOIDED') THEN 0 ELSE NULL END")

def downgrade():
    raise RuntimeError('Verified bank amounts must be preserved.')
