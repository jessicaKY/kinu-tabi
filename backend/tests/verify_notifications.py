"""Real isolated PostgreSQL outbox, simulated SMTP; never sends external mail."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import os
from unittest.mock import patch
import smtplib
from sqlalchemy import text
from app.database import get_engine
from app.notifications import sweep


def main():
    engine = get_engine()
    with engine.connect() as conn:
        name = conn.execute(text('SELECT current_database()')).scalar_one()
        if not name.endswith('_notifications_check'):
            raise RuntimeError('Requires an isolated _notifications_check database')
        if conn.execute(text('SELECT count(*) FROM notification_jobs')).scalar_one():
            raise RuntimeError('Requires an empty notification outbox')
    now = datetime.now(timezone.utc)
    checks = []
    messages = []
    mode = ['success']
    connections = []

    def ok(label, condition):
        if not condition:
            raise AssertionError(label)
        checks.append(label)

    class SMTP:
        def __init__(self, host, port, **kwargs):
            connections.append((port, 'context' in kwargs))
            if mode[0] == 'connect':
                raise OSError('isolated connection failure')
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def starttls(self, **kwargs):
            if mode[0] == 'tls': raise smtplib.SMTPException('isolated TLS failure')
        def login(self, *args):
            if mode[0] == 'auth': raise smtplib.SMTPAuthenticationError(535, b'fixture')
        def send_message(self, message):
            if mode[0] == 'uncertain': raise smtplib.SMTPServerDisconnected('isolated DATA uncertainty')
            if mode[0] == 'refused': raise smtplib.SMTPRecipientsRefused({'fixture@example.invalid': (550, b'fixture')})
            messages.append(message)
            return {}

    def add(kind='BOOKING_CONFIRMED', **extra):
        payload = {'bookingNo':'KT-FIXTURE', 'storeName':'淺草測試店', 'startTime':'2026-10-26T10:00:00+09:00',
                   'guests':[{'name':'Fixture'}], 'total':12000, 'planName':'經典和服',
                   'lineItems':[{'label':'方案', 'amount':12000}], **extra}
        with engine.begin() as conn:
            return conn.execute(text('''INSERT INTO notification_jobs(event_key,owner_uid,kind,recipient,payload,next_attempt_at,created_at)
                VALUES (:key,'fixture',:kind,'fixture@example.invalid',CAST(:payload AS jsonb),:now,:now) RETURNING id'''),
                {'key':str(len(checks))+':'+str(len(messages))+':'+kind, 'kind':kind, 'payload':json.dumps(payload), 'now':now}).scalar_one()

    def row(identifier):
        with engine.connect() as conn:
            return conn.execute(text('SELECT * FROM notification_jobs WHERE id=:id'), {'id':identifier}).mappings().one()

    def only(identifier):
        with engine.begin() as conn:
            conn.execute(text("UPDATE notification_jobs SET status='REVIEW_REQUIRED' WHERE id<>:id AND status='PENDING'"), {'id':identifier})

    env = {'SMTP_HOST':'fixture.invalid','SMTP_PORT':'587','SMTP_FROM':'noreply@example.invalid',
           'SMTP_USER':'fixture','SMTP_PASSWORD':'fixture-only','WEB_BASE_URL':'https://fixture.example.invalid'}
    with patch.dict(os.environ, env), patch('app.notifications.smtplib.SMTP', SMTP), patch('app.notifications.smtplib.SMTP_SSL', SMTP):
        identifier = add()
        with patch.dict(os.environ, {'SMTP_PASSWORD':''}): sweep(engine, now)
        ok('missing config leaves job pending without attempt or send', row(identifier)['status']=='PENDING' and row(identifier)['attempts']==0 and not messages)
        sweep(engine, now)
        ok('accepted SMTP marks SENT and records time', row(identifier)['status']=='SENT' and row(identifier)['sent_at']==now)
        content = messages[-1].get_content()
        ok('confirmation contains correct currency, store, time and member URL', all(s in content for s in ['NT$12,000','淺草測試店','2026-10-26T10:00:00+09:00','https://fixture.example.invalid/bookings/KT-FIXTURE']))
        ok('stable message identifier and exact recipient', messages[-1]['Message-ID']==f'<kinu-notification-{identifier}@kinu-tabi.local>' and messages[-1]['To']=='fixture@example.invalid')
        count = len(messages); sweep(engine, now+timedelta(hours=1))
        ok('sent job is never sent again', len(messages)==count)
        ok('587 uses STARTTLS transport without implicit TLS', connections[0]==(587,False))
        for kind in ['BOOKING_FAILED','BOOKING_CANCELLED','WEATHER_CANCELLED','REFUND_SUCCEEDED','REFUND_FAILED']:
            identifier=add(kind, refundAmount=3000, reason='隔離驗收原因'); sweep(engine, now)
            ok(kind+' template contains refund and reason', row(identifier)['status']=='SENT' and 'NT$3,000' in messages[-1].get_content() and '隔離驗收原因' in messages[-1].get_content())
        identifier=add(); os.environ['SMTP_PORT']='465'; sweep(engine,now); os.environ['SMTP_PORT']='587'
        ok('465 uses SMTP_SSL with certificate context', connections[-1]==(465,True) and row(identifier)['status']=='SENT')
        for failure in ['connect','tls','auth']:
            identifier=add(); only(identifier); mode[0]=failure; sweep(engine,now)
            ok(failure+' failure remains pending without sent timestamp', row(identifier)['status']=='PENDING' and row(identifier)['sent_at'] is None and row(identifier)['attempts']==1)
            sweep(engine,now+timedelta(minutes=4))
            ok(failure+' retry respects five-minute delay', row(identifier)['attempts']==1)
            mode[0]='success'; sweep(engine,now+timedelta(minutes=5))
            ok(failure+' recovery sends the original job once', row(identifier)['status']=='SENT' and row(identifier)['attempts']==2)
        identifier=add(); mode[0]='connect'
        for attempt in range(5): sweep(engine,now+timedelta(minutes=attempt*5))
        ok('retry budget ends in manual review after five attempts', row(identifier)['status']=='REVIEW_REQUIRED' and row(identifier)['attempts']==5)
        for failure in ['uncertain','refused']:
            identifier=add(); mode[0]=failure; sweep(engine,now)
            mode[0]='success'; count=len(messages); sweep(engine,now+timedelta(hours=1))
            ok(failure+' DATA result is not automatically resent', row(identifier)['status']=='REVIEW_REQUIRED' and row(identifier)['sent_at'] is None and len(messages)==count)
        identifier=add()
        with engine.begin() as conn:
            conn.execute(text("UPDATE notification_jobs SET status='SENDING',next_attempt_at=:expired WHERE id=:id"), {'id':identifier,'expired':now-timedelta(seconds=1)})
        count=len(messages); sweep(engine,now)
        ok('abandoned SENDING enters review without duplicate mail', row(identifier)['status']=='REVIEW_REQUIRED' and len(messages)==count)
        identifier=add(); count=len(messages)
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(lambda _:sweep(engine,now), range(6)))
        ok('six concurrent workers deliver one pending job once', row(identifier)['status']=='SENT' and row(identifier)['attempts']==1 and len(messages)==count+1)
    print(json.dumps({'database':name,'checksPassed':len(checks),'checks':checks,'externalEmailsSent':0,'smtpTransport':'simulated'},ensure_ascii=False,indent=2))


if __name__=='__main__': main()
