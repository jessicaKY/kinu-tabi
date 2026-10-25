"""User-approved TWD demo prices; preserve historical quote totals and currencies."""
from alembic import op

revision = '0004_twd_catalog'
down_revision = '0003_orders_bookings'
branch_labels = depends_on = None


def upgrade():
    op.execute('ALTER TABLE plans RENAME COLUMN price_jpy TO price_twd')
    op.execute('ALTER TABLE plans RENAME COLUMN additional_guest_price_jpy TO additional_guest_price_twd')
    op.execute('ALTER TABLE belts RENAME COLUMN price_jpy TO price_twd')
    op.execute('ALTER TABLE photography_options RENAME COLUMN price_jpy TO price_twd')
    op.execute('ALTER TABLE plans DROP CONSTRAINT plans_currency_check')
    op.execute("UPDATE plans SET currency='TWD'")
    op.execute("ALTER TABLE plans ALTER COLUMN currency SET DEFAULT 'TWD'")
    op.execute("ALTER TABLE plans ADD CONSTRAINT plans_currency_check CHECK(currency='TWD')")
    # Only the three explicitly approved demo plans and their extras are repriced.
    op.execute("UPDATE plans SET price_twd=12000,additional_guest_price_twd=7000 WHERE id='plan-classic'")
    op.execute("UPDATE plans SET price_twd=22000,additional_guest_price_twd=7000 WHERE id='plan-couple'")
    op.execute("UPDATE plans SET price_twd=15000,additional_guest_price_twd=7000 WHERE id='plan-outdoor'")
    op.execute("UPDATE belts SET price_twd=300 WHERE id IN ('belt-red','belt-green','belt-ivory')")
    op.execute("UPDATE photography_options SET price_twd=3000 WHERE id='photo-outdoor'")


def downgrade():
    raise RuntimeError('台幣價格不可自動推回日圓；請先以備份規劃還原，勿在有資料的資料庫 downgrade。')
