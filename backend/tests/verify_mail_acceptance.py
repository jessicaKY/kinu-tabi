"""Isolated delivery command integration; SMTP substitute, never external mail."""
from unittest.mock import patch
import json
import os
from sqlalchemy import text
from app.database import get_engine
from app.send_mail_acceptance import run, KINDS


def main():
    engine=get_engine()
    with engine.connect() as conn:
        if not conn.execute(text('SELECT current_database()')).scalar_one().endswith('_mail_delivery_check'):
            raise RuntimeError('isolated database required')
        if conn.execute(text('SELECT count(*) FROM notification_jobs')).scalar_one():raise RuntimeError('empty outbox required')
    messages=[];checks=[]
    def ok(name,value):
        if not value:raise AssertionError(name)
        checks.append(name)
    class SMTP:
        def __init__(self,*args,**kwargs):pass
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def starttls(self,**kwargs):pass
        def login(self,*args):pass
        def send_message(self,message):messages.append(message);return {}
    with patch.dict(os.environ,{'SMTP_HOST':'fixture.invalid','SMTP_USER':'fixture','SMTP_PASSWORD':'','SMTP_FROM':'fixture@example.invalid'}):
        try:run(engine,'fixture@example.invalid',KINDS[0],'fixture')
        except ValueError:ok('missing password cannot create or send a job',not messages)
        else:raise AssertionError('accepted missing password')
    with patch.dict(os.environ,{'SMTP_HOST':'fixture.invalid','SMTP_PORT':'587','SMTP_USER':'fixture','SMTP_PASSWORD':'fixture','SMTP_FROM':'fixture@example.invalid'}),patch('app.notifications.smtplib.SMTP',SMTP):
        for kind in KINDS:
            result=run(engine,'fixture@example.invalid',kind,'fixture')
            ok(kind+' sends a clearly identified test only',result['status']=='SENT' and '[驗收測試]' in messages[-1]['Subject'] and '沒有成立、取消或退款' in messages[-1].get_content())
            ok(kind+' reports unverified inbox receipt',result['inboxReceiptVerified'] is False and '-test-' in result['messageId'])
        count=len(messages)
        run(engine,'fixture@example.invalid',KINDS[0],'fixture')
        ok('same acceptance key never resends',len(messages)==count)
        try:run(engine,'other@example.invalid',KINDS[0],'fixture')
        except ValueError:ok('same key cannot change recipient',len(messages)==count)
        else:raise AssertionError('changed recipient accepted')
        try:run(engine,'fixture@example.invalid\nBcc:other@example.invalid',KINDS[0],'new')
        except ValueError:ok('recipient header injection rejected',len(messages)==count)
        else:raise AssertionError('invalid email accepted')
        with engine.begin() as conn:
            conn.execute(text("UPDATE notification_jobs SET status='PENDING' WHERE id=(SELECT max(id) FROM notification_jobs)"))
        try:run(engine,'fixture@example.invalid',KINDS[0],'new')
        except ValueError:ok('unrelated pending notification prevents sending',len(messages)==count)
        else:raise AssertionError('unrelated pending accepted')
    print(json.dumps({'checksPassed':len(checks),'checks':checks,'externalEmailsSent':0},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
