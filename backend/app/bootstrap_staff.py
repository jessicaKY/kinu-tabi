"""Bind the explicitly configured administrator to a verified, recently synced UID."""
from datetime import datetime,timedelta,timezone
import os
from sqlalchemy import text
from app.database import get_engine
from app.booking import lock
from app.lifecycle import audit


def main():
    email=os.environ.get('BOOTSTRAP_ADMIN_EMAIL','').strip().casefold()
    if not email:raise SystemExit('尚未設定指定管理員Email。')
    now=datetime.now(timezone.utc)
    with get_engine().begin() as conn:
        lock(conn,'staff-bootstrap')
        profiles=conn.execute(text('''SELECT uid,updated_at FROM member_profiles WHERE lower(email)=:email
          AND email_verified AND NOT EXISTS(SELECT 1 FROM account_deletions d WHERE d.uid=member_profiles.uid)'''),{'email':email}).mappings().all()
        if len(profiles)!=1:raise SystemExit('指定帳號尚未登入並完成會員同步，或身分對應不唯一；沒有授予權限。')
        uid=profiles[0]['uid']
        existing=list(conn.execute(text("SELECT DISTINCT uid FROM staff_grants WHERE role='ADMIN' AND active")).scalars())
        if existing and existing!=[uid]:raise SystemExit('已有其他總管理員，請依權限移交流程處理，未變更權限。')
        if not existing and profiles[0]['updated_at']<now-timedelta(minutes=15):raise SystemExit('請先以指定帳號登入，更新會員驗證後再初始化。')
        conn.execute(text("INSERT INTO staff_grants(uid,store_id,role,can_refund) SELECT :uid,id,'ADMIN',true FROM stores ON CONFLICT(uid,store_id) DO NOTHING"),{'uid':uid})
        audit(conn,uid,None,'BOOTSTRAP_ADMIN',uid,now)
    print('已將指定的已驗證會員設為兩門市總管理員，包含退款權限；未輸出會員識別或秘密。')


if __name__=='__main__':main()
