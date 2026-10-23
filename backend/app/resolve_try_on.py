"""Operator-only local reconciliation. Never calls the image provider or retries jobs."""
import argparse
from datetime import datetime,timedelta,timezone
from sqlalchemy import text
from app.booking import lock,fail
from app.try_on_quota import settle
from app.try_on_images import stored_path,validate_result
from app.try_on import next_midnight


def resolve(engine,identifier,outcome,*,confirmed=False,now=None):
    if outcome not in ('saved-result','confirmed-failure') or not confirmed:
        raise ValueError('Operator must explicitly confirm the checked outcome')
    now=now or datetime.now(timezone.utc)
    with engine.begin() as conn:
        row=conn.execute(text('SELECT * FROM ai_try_on.jobs WHERE id=:id'),{'id':identifier}).mappings().first()
        if not row:fail('查無任務。',404)
        lock(conn,'owner:'+row['owner_uid'])
        row=conn.execute(text('SELECT * FROM ai_try_on.jobs WHERE id=:id FOR UPDATE'),{'id':identifier}).mappings().one()
        if row['status']!='UNKNOWN':fail('僅處理結果待確認的任務。')
        path=stored_path(identifier,'result')
        if outcome=='saved-result':
            content=path.read_bytes()
            mime='image/png' if content.startswith(b'\x89PNG') else 'image/jpeg'
            validate_result(content,mime)
            completed=row['completed_at'] or row['started_at'] or row['created_at']
            expires=next_midnight(completed) if row['source']=='MCP' else completed+timedelta(days=7)
            conn.execute(text("UPDATE ai_try_on.jobs SET status=:status,completed_at=:completed,expires_at=:expires,mime_type=:mime,error_code=NULL,message=NULL WHERE id=:id"),{'id':identifier,'completed':completed,'expires':expires,'mime':mime,'status':'EXPIRED' if expires<=now else 'SUCCEEDED'})
            settle(conn,row,'CHARGED')
            if expires<=now:
                path.unlink(missing_ok=True)
        else:
            if path.is_file():raise ValueError('A local result exists; inspect it before declaring failure')
            conn.execute(text("UPDATE ai_try_on.jobs SET status='FAILED',completed_at=:now,error_code='OPERATOR_CONFIRMED_FAILURE',message='已查核無可用生成結果。' WHERE id=:id"),{'id':identifier,'now':now})
            settle(conn,row,'RELEASED')
    return outcome


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--job',required=True)
    parser.add_argument('--outcome',choices=['saved-result','confirmed-failure'],required=True)
    parser.add_argument('--confirmed',action='store_true',help='Only after checking the original request/result; never assume timeout means failure')
    args=parser.parse_args()
    from app.database import get_engine
    print(resolve(get_engine(),args.job,args.outcome,confirmed=args.confirmed))

if __name__=='__main__':main()
