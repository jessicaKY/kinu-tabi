"""Durable one-payment-per-hold orders and confirmed reservations."""
from alembic import op

revision = '0003_orders_bookings'
down_revision = '0002_quotes_holds'
branch_labels = depends_on = None


def upgrade():
    # Legacy quotes retain their original currency; never reinterpret a historical total.
    op.execute("ALTER TABLE pricing_quotes ADD COLUMN currency text NOT NULL DEFAULT 'JPY' CHECK(currency IN ('JPY','TWD'))")
    op.execute("ALTER TABLE pricing_quotes ALTER COLUMN currency SET DEFAULT 'TWD'")
    op.execute('''CREATE TABLE payment_orders (
      order_no text PRIMARY KEY, owner_uid text NOT NULL,
      hold_id text NOT NULL UNIQUE REFERENCES resource_holds(id),
      quote_id text NOT NULL REFERENCES pricing_quotes(id),
      request_key text NOT NULL, request_hash text NOT NULL,
      currency text NOT NULL CHECK(currency='TWD'), total integer NOT NULL CHECK(total>0),
      merchant_id text NOT NULL, bank_transaction_id text NOT NULL UNIQUE,
      rec_trade_id text UNIQUE,
      payment_status text NOT NULL CHECK(payment_status IN ('PAYMENT_PENDING','PAID','FAILED','REVIEW_REQUIRED','REFUND_REQUIRED')),
      provider_status integer, review_reason text,
      created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL,
      last_checked_at timestamptz, next_check_at timestamptz NOT NULL,
      reconcile_attempts integer NOT NULL DEFAULT 0 CHECK(reconcile_attempts>=0),
      UNIQUE(owner_uid,request_key))''')
    op.execute('''CREATE TABLE bookings (
      booking_no text PRIMARY KEY, owner_uid text NOT NULL,
      order_no text NOT NULL UNIQUE REFERENCES payment_orders(order_no),
      hold_id text NOT NULL UNIQUE REFERENCES resource_holds(id),
      status text NOT NULL CHECK(status='CONFIRMED'),
      snapshot jsonb NOT NULL, created_at timestamptz NOT NULL)''')
    op.execute('''CREATE TABLE payment_events (
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      order_no text NOT NULL REFERENCES payment_orders(order_no),
      event_type text NOT NULL, provider_status integer,
      created_at timestamptz NOT NULL)''')
    op.execute("CREATE INDEX ix_pending_payment_checks ON payment_orders(next_check_at) WHERE payment_status='PAYMENT_PENDING'")
    op.execute('CREATE INDEX ix_booking_owner ON bookings(owner_uid,created_at DESC)')


def downgrade():
    for name in ('payment_events','bookings','payment_orders'):
        op.drop_table(name)
    op.drop_column('pricing_quotes','currency')
