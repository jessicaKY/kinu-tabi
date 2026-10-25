"""Only add quota settlement columns; preserve existing orders, images and usage."""
import json,os,sys
from pathlib import Path
from sqlalchemy import text
from alembic import command
from alembic.config import Config
root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root))
for line in (root/'.env').read_text().splitlines():
    if '=' in line and not line.lstrip().startswith('#'):
        key,value=line.split('=',1)
        if key in ('POSTGRES_DB','POSTGRES_USER','POSTGRES_PASSWORD','POSTGRES_PORT'):
            os.environ[key]=value.strip().strip('"').strip("'")
os.environ.update(DB_HOST='127.0.0.1',DB_PORT=os.environ.get('POSTGRES_PORT','55432'))
from app.database import get_engine
engine=get_engine()
def snapshot():
    with engine.connect() as c:
        c.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
        values={}
        for table,projection in [('bookings','to_jsonb(t)'),('payment_orders','to_jsonb(t)'),('kimono_inventory','to_jsonb(t)'),('belt_inventory','to_jsonb(t)'),('ai_try_on.jobs',"jsonb_build_object('id',id,'status',status,'source',source,'created_at',created_at,'expires_at',expires_at)"),('ai_try_on.daily_usage',"jsonb_build_object('owner_uid',owner_uid,'japan_date',japan_date,'used',used)")]:
            values[table]=dict(c.execute(text(f"SELECT count(*) count,md5(COALESCE(string_agg(({projection})::text,'|' ORDER BY ({projection})::text),'')) hash FROM {table} t")).mappings().one())
        values['schema']=c.execute(text('SELECT version_num FROM alembic_version')).scalar_one()
        values['active']=c.execute(text("SELECT count(*) FROM ai_try_on.jobs WHERE status IN ('QUEUED','PROCESSING','UNKNOWN')")).scalar_one()
        return values
before=snapshot()
assert before['schema'] in ('0015_payment_environment','0016_website_quota'),'Unexpected schema, do not alter another task'
assert before['active']==0,'Wait for current Try-On jobs; never interrupt or automatically retry them'
command.upgrade(Config(str(root/'alembic.ini')),'0016_website_quota')
after=snapshot()
assert all(before[k]==after[k] for k in before if k!='schema'),'Existing data changed; inspect evidence'
record={'before':before,'after':after,'existingDataUnchanged':True,'oldJobsKeepOriginalAccounting':True}
(root/'docs/website-quota-activation-2026-10-22.json').write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(record,ensure_ascii=False))
