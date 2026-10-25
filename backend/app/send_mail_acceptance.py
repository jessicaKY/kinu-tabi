"""Send one explicitly selected test notification from an isolated outbox only."""
import argparse
from datetime import datetime, timedelta, timezone
import json
import re
import sys
from sqlalchemy import text
from app.database import get_engine
from app.notifications import configured, sweep, message_id

KINDS=('BOOKING_CONFIRMED','BOOKING_FAILED','BOOKING_CANCELLED','WEATHER_CANCELLED','REFUND_SUCCEEDED','REFUND_FAILED')


def run(engine, recipient, kind, event_key):
    if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', recipient):
        raise ValueError('Invalid test recipient')
    if kind not in KINDS or not re.fullmatch(r'[a-zA-Z0-9_-]{1,60}',event_key):
        raise ValueError('Invalid notification kind or acceptance identifier')
    if not configured():
        raise ValueError('SMTP settings incomplete; no job created and no email sent')
    now=datetime.now(timezone.utc)
    key='MAIL_ACCEPTANCE:'+event_key+':'+kind
    payload={'bookingNo':None,'orderNo':'MAIL-TEST-NOT-A-BOOKING','storeName':'系統寄信驗收（非實際預約）',
             'startTime':(now+timedelta(days=2)).astimezone(timezone(timedelta(hours=9))).isoformat(),
             'guests':[{'name':'驗收測試','role':'FEMALE','kimonoName':'白底紫玫瑰和服（驗收範例）','beltName':None}],'total':12000,'planName':'系統寄信驗收－非實際預約',
             'lineItems':[{'label':'虛構測試方案，沒有付款或成立預約','amount':12000}],
             'reason':'這是指定收件人的通知測試，沒有成立、取消或退款任何訂單。','acceptanceTest':True}
    if kind!='BOOKING_CONFIRMED':payload['refundAmount']=3000
    with engine.begin() as conn:
        database=conn.execute(text('SELECT current_database()')).scalar_one()
        if not database.endswith('_mail_delivery_check'):
            raise ValueError('Requires a dedicated _mail_delivery_check database')
        if conn.execute(text("SELECT 1 FROM notification_jobs WHERE (status='PENDING' OR status='SENDING') AND event_key<>:key LIMIT 1"),{'key':key}).first():
            raise ValueError('Another pending job exists; refusing to send an unrelated notification')
        prior=conn.execute(text('SELECT recipient FROM notification_jobs WHERE event_key=:key'),{'key':key}).scalar_one_or_none()
        if prior and prior!=recipient:
            raise ValueError('Acceptance identifier already belongs to another recipient')
        conn.execute(text('''INSERT INTO notification_jobs(event_key,owner_uid,kind,recipient,payload,next_attempt_at,created_at)
            VALUES (:key,'mail-acceptance',:kind,:recipient,CAST(:payload AS jsonb),:now,:now) ON CONFLICT(event_key) DO NOTHING'''),
            {'key':key,'kind':kind,'recipient':recipient,'payload':json.dumps(payload),'now':now})
    sweep(engine,now)
    with engine.connect() as conn:
        row=conn.execute(text('SELECT id,status,attempts,sent_at FROM notification_jobs WHERE event_key=:key'),{'key':key}).mappings().one()
    return {'database':database,'kind':kind,**dict(row),'messageId':message_id({'id':row['id'],'event_key':key,'payload':payload}),
            'inboxReceiptVerified':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--recipient',required=True)
    parser.add_argument('--kind',choices=KINDS,required=True)
    parser.add_argument('--event-key',required=True,help='Stable identifier; reuse to prevent duplicate sending')
    args=parser.parse_args()
    try:
        result=run(get_engine(),args.recipient,args.kind,args.event_key)
    except Exception as exc:
        # Never print exception payloads containing connection credentials or addresses.
        print('Mail acceptance did not complete: '+type(exc).__name__,file=sys.stderr)
        return 1
    print(json.dumps(result,default=str,ensure_ascii=False,indent=2))
    return 0 if result['status']=='SENT' else 1


if __name__=='__main__':raise SystemExit(main())
