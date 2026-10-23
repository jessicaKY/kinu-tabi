"""Merge two already applied additive branches; verify business data unchanged."""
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
e=get_engine()
def snapshot():
    with e.connect() as c:
        result={'versions':sorted(c.execute(text('SELECT version_num FROM alembic_version')).scalars())}
        for table in ('bookings','payment_orders','kimono_inventory','belt_inventory','ai_try_on.jobs','ai_try_on.daily_usage'):
            result[table]=dict(c.execute(text(f"SELECT count(*) count,md5(COALESCE(string_agg(to_jsonb(t)::text,'|' ORDER BY to_jsonb(t)::text),'')) hash FROM {table} t")).mappings().one())
        return result
before=snapshot()
assert before['versions'] in [['0015_outfit_combinations','0016_website_quota'],['0017_merge_catalog_quota']]
command.upgrade(Config(str(root/'alembic.ini')),'0017_merge_catalog_quota')
after=snapshot()
assert all(before[k]==after[k] for k in before if k!='versions')
record={'before':before,'after':after,'businessDataUnchanged':True}
(root/'docs/website-quota-merge-2026-10-22.json').write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({'versionsBefore':before['versions'],'versionsAfter':after['versions'],'businessDataUnchanged':True}))
