"""Verified member profiles and guarded deletion with a durable tombstone."""
from datetime import timedelta
import os
import secrets
from typing import Annotated
import httpx
from fastapi import Depends,Request
from pydantic import StrictBool
from sqlalchemy import text
from app.booking import Model,fail,lock,ACTIVE
from app.identity import member


def blockers(conn,uid,now):
    reasons=[]
    if conn.execute(text(f'SELECT 1 FROM resource_holds h WHERE owner_uid=:uid AND {ACTIVE} AND h.status<>\'CONFIRMED\' LIMIT 1'),{'uid':uid,'now':now}).first(): reasons.append('仍有有效暫留或付款待確認')
    if conn.execute(text("SELECT 1 FROM bookings WHERE owner_uid=:uid AND status NOT IN ('COMPLETED','CANCELLED','NO_SHOW') LIMIT 1"),{'uid':uid}).first():reasons.append('仍有未完成的預約、出借或歸還整備')
    if conn.execute(text("SELECT 1 FROM payment_orders WHERE owner_uid=:uid AND payment_status IN ('PAYMENT_PENDING','REVIEW_REQUIRED','REFUND_REQUIRED') LIMIT 1"),{'uid':uid}).first():reasons.append('仍有交易異常待處理')
    if conn.execute(text("SELECT 1 FROM refunds r JOIN payment_orders p ON p.order_no=r.order_no WHERE p.owner_uid=:uid AND r.status<>'SUCCEEDED' LIMIT 1"),{'uid':uid}).first():reasons.append('退款尚未完成或失敗尚未處理')
    if conn.execute(text("SELECT 1 FROM staff_grants WHERE uid=:uid AND active LIMIT 1"),{'uid':uid}).first():reasons.append('此帳號仍有門市管理權限，須先移交並解除權限')
    return reasons


def purge(conn,uid,now):
    # Only completed/cancelled/no-show accounts can enter the tombstoned deletion workflow.
    args={'uid':uid}
    conn.execute(text('DELETE FROM saved_look_requests WHERE owner_uid=:uid'),args)
    conn.execute(text('DELETE FROM saved_looks WHERE owner_uid=:uid'),args)
    from app.try_on_storage import erase_member
    erase_member(conn,uid)
    conn.execute(text('DELETE FROM notification_jobs WHERE owner_uid=:uid'),args)
    conn.execute(text("""UPDATE inventory_units SET status='MAINTENANCE' WHERE status='RENTED' AND id IN
      (SELECT a.unit_id FROM unit_allocations a JOIN bookings b ON b.booking_no=a.booking_no WHERE b.owner_uid=:uid)"""),args)
    for table in ('rental_records','unit_allocations','booking_tickets','booking_checkins','refunds','booking_cancellations'):
        conn.execute(text(f'DELETE FROM {table} WHERE booking_no IN (SELECT booking_no FROM bookings WHERE owner_uid=:uid)'),args)
    conn.execute(text('DELETE FROM bookings WHERE owner_uid=:uid'),args)
    conn.execute(text('DELETE FROM refunds WHERE order_no IN (SELECT order_no FROM payment_orders WHERE owner_uid=:uid)'),args)
    conn.execute(text('DELETE FROM payment_events WHERE order_no IN (SELECT order_no FROM payment_orders WHERE owner_uid=:uid)'),args)
    conn.execute(text('DELETE FROM payment_orders WHERE owner_uid=:uid'),args)
    conn.execute(text('DELETE FROM hold_items WHERE hold_id IN (SELECT id FROM resource_holds WHERE owner_uid=:uid)'),args)
    for table in ('resource_holds','pricing_quotes','booking_drafts'):conn.execute(text(f'DELETE FROM {table} WHERE owner_uid=:uid'),args)
    conn.execute(text('DELETE FROM staff_grants WHERE uid=:uid'),args)
    conn.execute(text('DELETE FROM member_profiles WHERE uid=:uid'),args)
    # Redact person attribution while preserving non-identifying operational accounting events.
    conn.execute(text("UPDATE operation_audits SET actor_uid='DELETED_MEMBER',details='{}'::jsonb WHERE actor_uid=:uid"),args)
    conn.execute(text("UPDATE account_deletions SET status='COMPLETED',completed_at=:now WHERE uid=:uid"),{'uid':uid,'now':now})


class DeleteInput(Model):
    confirmed: StrictBool


def install(app):
    from app.main import response
    UID=Annotated[str,Depends(member)]

    @app.put('/api/account')
    def sync(request: Request,uid: UID):
        claims=request.state.member_claims;now=request.app.state.clock()
        with request.app.state.engine.begin() as conn:
            lock(conn,'owner:'+uid)
            conn.execute(text('''INSERT INTO member_profiles VALUES (:uid,:email,true,:now,:now)
              ON CONFLICT(uid) DO UPDATE SET email=EXCLUDED.email,email_verified=true,updated_at=EXCLUDED.updated_at'''),
              {'uid':uid,'email':claims.get('email',''),'now':now})
        return response({'uid':uid,'email':claims.get('email',''),'emailVerified':True})

    @app.get('/api/account')
    def profile(request: Request,uid: UID):
        return response({'uid':uid,'email':request.state.member_claims.get('email',''),'emailVerified':True})

    @app.post('/api/account/deletion-check')
    def check(request: Request,uid: UID):
        with request.app.state.engine.begin() as conn:
            lock(conn,'owner:'+uid)
            reasons=blockers(conn,uid,request.app.state.clock())
            return response({'canDelete':not reasons,'blockers':reasons,'requiresRecentLogin':True,'backupRetentionDays':10})

    @app.delete('/api/account')
    def delete(body: DeleteInput,request: Request,uid: UID):
        if not body.confirmed:fail('請確認永久刪除帳號。',422)
        claims=request.state.member_claims;now=request.app.state.clock()
        if now.timestamp()-claims.get('auth_time',0)>300:fail('永久刪帳前請重新驗證密碼，再確認刪除。',401)
        token=request.headers['authorization'][7:]
        key=os.environ.get('FIREBASE_WEB_API_KEY','')
        if not key:fail('帳號刪除服務尚未設定。',503)
        with request.app.state.engine.begin() as conn:
            lock(conn,'owner:'+uid,allow_deleted=True)
            reasons=blockers(conn,uid,now)
            if reasons:fail('不能刪帳：'+'；'.join(reasons))
            conn.execute(text("INSERT INTO account_deletions VALUES (:uid,:id,'REQUESTED',:now,NULL,:deadline) ON CONFLICT(uid) DO NOTHING"),
              {'uid':uid,'id':'KD'+secrets.token_hex(10).upper(),'now':now,'deadline':now+timedelta(days=10)})
            identifier=conn.execute(text('SELECT id FROM account_deletions WHERE uid=:uid'),{'uid':uid}).scalar_one()
            from app.retention import record_deletion
            record_deletion(uid,identifier,'REQUESTED',now)
        # The local tombstone immediately blocks other member operations even if Firebase times out.
        completed=False
        try:
            res=httpx.post('https://identitytoolkit.googleapis.com/v1/accounts:delete',params={'key':key},json={'idToken':token},timeout=10)
            completed=res.status_code==200
        except httpx.HTTPError:pass
        with request.app.state.engine.begin() as conn:
            lock(conn,'owner:'+uid,allow_deleted=True)
            if completed:
                record_deletion(uid,identifier,'COMPLETED',now)
                purge(conn,uid,now)
            else:
                conn.execute(text("UPDATE account_deletions SET status='FIREBASE_PENDING' WHERE uid=:uid"),{'uid':uid})
                record_deletion(uid,identifier,'FIREBASE_PENDING',now)
        return response({'status':'COMPLETED' if completed else 'FIREBASE_PENDING',
                         'message':'帳號與本站交易資料已刪除。' if completed else '本站已停用帳號；Firebase刪除結果待查核，尚未宣告刪除完成。'})
