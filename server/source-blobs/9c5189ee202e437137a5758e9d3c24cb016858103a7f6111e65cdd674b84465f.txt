"""Booking lifecycle, scoped staff permissions, cancellation, refunds and tickets."""
from alembic import op

revision = '0006_booking_services'
down_revision = '0005_authorization_state'
branch_labels = depends_on = None


def upgrade():
    op.execute('ALTER TABLE bookings DROP CONSTRAINT bookings_status_check')
    op.execute("ALTER TABLE bookings ADD CONSTRAINT bookings_status_check CHECK(status IN ('CONFIRMED','CHECKED_IN','REDEEMED','RENTED','RETURNED','COMPLETED','CANCELLED','NO_SHOW'))")
    op.execute('ALTER TABLE payment_orders DROP CONSTRAINT payment_orders_payment_status_check')
    op.execute("ALTER TABLE payment_orders ADD CONSTRAINT payment_orders_payment_status_check CHECK(payment_status IN ('PAYMENT_PENDING','AUTHORIZED','PAID','FAILED','REVIEW_REQUIRED','REFUND_REQUIRED','PARTIALLY_REFUNDED','REFUNDED','VOIDED'))")
    op.execute('''CREATE TABLE staff_grants (
      uid text NOT NULL, store_id text NOT NULL REFERENCES stores(id),
      role text NOT NULL CHECK(role IN ('STAFF','ADMIN')), can_refund boolean NOT NULL DEFAULT false,
      active boolean NOT NULL DEFAULT true, PRIMARY KEY(uid,store_id))''')
    op.execute('''CREATE TABLE operation_audits (
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, actor_uid text NOT NULL,
      store_id text REFERENCES stores(id), action text NOT NULL, target_id text NOT NULL,
      details jsonb NOT NULL DEFAULT '{}', created_at timestamptz NOT NULL)''')
    op.execute('''CREATE TABLE booking_cancellations (
      id text PRIMARY KEY, booking_no text NOT NULL REFERENCES bookings(booking_no),
      kind text NOT NULL CHECK(kind IN ('MEMBER','MERCHANT','WEATHER')),
      actor_uid text NOT NULL, reason text NOT NULL, amount integer NOT NULL CHECK(amount>=0),
      created_at timestamptz NOT NULL, UNIQUE(booking_no,kind))''')
    op.execute('''CREATE TABLE refunds (
      id text PRIMARY KEY, booking_no text REFERENCES bookings(booking_no),
      order_no text NOT NULL REFERENCES payment_orders(order_no),
      cancellation_id text UNIQUE REFERENCES booking_cancellations(id),
      amount integer NOT NULL CHECK(amount>0), currency text NOT NULL CHECK(currency='TWD'),
      status text NOT NULL CHECK(status IN ('REQUESTED','PROCESSING','SUCCEEDED','FAILED','REVIEW_REQUIRED')),
      bank_refund_id text UNIQUE NOT NULL, provider_refund_id text UNIQUE,
      actor_uid text, provider_status integer, is_captured boolean,
      created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL,
      next_check_at timestamptz, attempts integer NOT NULL DEFAULT 0,
      UNIQUE(order_no,bank_refund_id))''')
    op.execute('''CREATE TABLE booking_tickets (
      booking_no text PRIMARY KEY REFERENCES bookings(booking_no),
      token_hash text, expires_at timestamptz, issued_at timestamptz,
      redeemed_at timestamptz, redeemed_by text)''')
    op.execute('''CREATE TABLE booking_checkins (
      booking_no text PRIMARY KEY REFERENCES bookings(booking_no), actor_uid text NOT NULL,
      checked_in_at timestamptz NOT NULL, attendees jsonb NOT NULL)''')
    op.execute('''CREATE TABLE notification_jobs (
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, event_key text NOT NULL UNIQUE,
      owner_uid text NOT NULL, booking_no text REFERENCES bookings(booking_no),
      kind text NOT NULL, recipient text NOT NULL, payload jsonb NOT NULL,
      status text NOT NULL DEFAULT 'PENDING' CHECK(status IN ('PENDING','SENDING','SENT','REVIEW_REQUIRED')),
      attempts integer NOT NULL DEFAULT 0, next_attempt_at timestamptz NOT NULL,
      created_at timestamptz NOT NULL, sent_at timestamptz)''')
    op.execute('CREATE INDEX ix_refunds_pending ON refunds(next_check_at) WHERE status IN (\'PROCESSING\',\'REVIEW_REQUIRED\')')


def downgrade():
    raise RuntimeError('Preserve existing payment and lifecycle records; downgrade requires an explicit migration plan.')
