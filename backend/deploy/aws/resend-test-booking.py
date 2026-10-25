"""One authorized alternate-recipient copy of the named cloud Sandbox booking.

Run inside the existing test API container. Does not alter booking ownership,
contact information, SMTP configuration or the original notification.
"""
from datetime import datetime, timezone
import json
from sqlalchemy import text
from app.database import get_engine
from app.notifications import configured, sweep

BOOKING = 'KBF5755D43377BCD5B'
RECIPIENT = 'phys21975@gmail.com'
EVENT = 'CLOUD_TEST_COPY:' + BOOKING + ':phys21975'

def main():
    engine = get_engine()
    if not configured():
        raise RuntimeError('SMTP not configured')
    with engine.begin() as conn:
        if conn.execute(text('SELECT current_database()')).scalar_one() != 'kinu_test':
            raise RuntimeError('Only the named test database is allowed')
        booking = conn.execute(text('SELECT status FROM bookings WHERE booking_no=:booking'), {'booking': BOOKING}).scalar_one()
        if booking != 'CONFIRMED':
            raise RuntimeError('Test booking is no longer confirmed')
        original = conn.execute(text("""SELECT owner_uid,payload FROM notification_jobs
            WHERE kind='BOOKING_CONFIRMED' AND payload->>'bookingNo'=:booking AND status='SENT'
            ORDER BY id LIMIT 1"""), {'booking': BOOKING}).mappings().one()
        if original['payload']['total'] != 12300:
            raise RuntimeError('Unexpected test booking')
        pending = conn.execute(text("""SELECT count(*) FROM notification_jobs
            WHERE status IN ('PENDING','SENDING') AND event_key<>:key"""), {'key': EVENT}).scalar_one()
        if pending:
            raise RuntimeError('Unrelated notification pending; no dispatch attempted')
        now = datetime.now(timezone.utc)
        conn.execute(text("""INSERT INTO notification_jobs
            (event_key,owner_uid,kind,recipient,payload,next_attempt_at,created_at)
            VALUES (:key,:owner,'BOOKING_CONFIRMED',:recipient,CAST(:payload AS jsonb),:now,:now)
            ON CONFLICT(event_key) DO NOTHING"""),
            {'key': EVENT, 'owner': original['owner_uid'], 'recipient': RECIPIENT,
             'payload': json.dumps(original['payload']), 'now': now})
        prior = conn.execute(text('SELECT recipient FROM notification_jobs WHERE event_key=:key'), {'key': EVENT}).scalar_one()
        if prior != RECIPIENT:
            raise RuntimeError('Recipient mismatch')
    sweep(engine, datetime.now(timezone.utc))
    with engine.connect() as conn:
        job = dict(conn.execute(text('SELECT id,status,attempts,sent_at FROM notification_jobs WHERE event_key=:key'), {'key': EVENT}).mappings().one())
    print(json.dumps({'bookingNo': BOOKING, 'recipient': RECIPIENT, **job,
                     'bookingOwnershipChanged': False, 'inboxReceiptVerified': False}, default=str))
    if job['status'] != 'SENT':
        raise RuntimeError('Delivery not confirmed; do not create another event key')

if __name__ == '__main__':
    main()
