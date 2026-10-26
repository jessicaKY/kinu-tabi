"""User-confirmed policy: verified authorization confirms booking before capture."""
from alembic import op

revision='0005_authorization_state'
down_revision='0004_twd_catalog'
branch_labels=depends_on=None


def upgrade():
    op.execute('ALTER TABLE payment_orders DROP CONSTRAINT payment_orders_payment_status_check')
    op.execute("ALTER TABLE payment_orders ADD CONSTRAINT payment_orders_payment_status_check CHECK(payment_status IN ('PAYMENT_PENDING','AUTHORIZED','PAID','FAILED','REVIEW_REQUIRED','REFUND_REQUIRED'))")
    op.execute('DROP INDEX ix_pending_payment_checks')
    op.execute("CREATE INDEX ix_pending_payment_checks ON payment_orders(next_check_at) WHERE payment_status IN ('PAYMENT_PENDING','AUTHORIZED')")


def downgrade():
    raise RuntimeError('有授權中訂單時不可自動降版；請先查核交易並規劃還原。')
