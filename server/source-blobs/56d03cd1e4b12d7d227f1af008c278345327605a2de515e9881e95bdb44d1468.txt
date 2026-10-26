"""Website-only quota settlement. Call while holding the member transaction lock."""
from sqlalchemy import text


def settle(conn, job, outcome):
    if outcome not in ('CHARGED','RELEASED'):
        raise ValueError('Invalid settlement')
    changed=conn.execute(text("""UPDATE ai_try_on.jobs SET quota_state=:outcome
      WHERE id=:id AND quota_state='RESERVED' AND source='WEBSITE' RETURNING owner_uid,quota_date"""),
      {'id':job['id'],'outcome':outcome}).mappings().first()
    if changed:
        conn.execute(text('''UPDATE ai_try_on.daily_usage SET reserved=reserved-1,used=used+:charge
          WHERE owner_uid=:uid AND japan_date=:day'''),
          {'uid':changed['owner_uid'],'day':changed['quota_date'],'charge':int(outcome=='CHARGED')})


def release_cancelled(conn, session_id):
    rows=conn.execute(text("SELECT * FROM ai_try_on.jobs WHERE session_id=:id AND status IN ('CANCELLED','DELETED') AND quota_state='RESERVED'"),{'id':session_id}).mappings().all()
    for row in rows:
        settle(conn,row,'RELEASED')
