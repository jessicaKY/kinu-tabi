"""Apply only the additive collection migration; verify transaction/stock hashes."""
import json
import os
from pathlib import Path
import sys
from alembic import command
from alembic.config import Config
from sqlalchemy import text

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
for line in (ROOT/'.env').read_text().splitlines():
    if '=' in line and not line.lstrip().startswith('#'):
        key,value=line.split('=',1)
        if key in ('POSTGRES_DB','POSTGRES_USER','POSTGRES_PASSWORD','POSTGRES_PORT'):
            os.environ[key]=value.strip().strip('"').strip("'")
os.environ.update(DB_HOST='127.0.0.1',DB_PORT=os.environ.get('POSTGRES_PORT','55432'))
from app.database import get_engine
engine=get_engine()

def snapshot():
    with engine.connect() as conn:
        conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
        result={}
        for table in ('bookings','payment_orders','kimono_inventory','belt_inventory','inventory_units'):
            result[table]=dict(conn.execute(text(f"SELECT count(*) count,md5(COALESCE(string_agg(to_jsonb(t)::text,'|' ORDER BY to_jsonb(t)::text),'')) hash FROM {table} t")).mappings().one())
        result['schema']=conn.execute(text('SELECT version_num FROM alembic_version')).scalar_one()
        return result

before=snapshot()
assert before['schema'] in ('0012_catalog_previews','0013_saved_looks'), 'Unexpected schema: do not alter other work'
command.upgrade(Config(str(ROOT/'alembic.ini')),'0013_saved_looks')
after=snapshot()
assert all(before[k]==after[k] for k in before if k!='schema'), 'Business records changed during activation; inspect before claiming unchanged'
record={'before':before,'after':after,'businessDataUnchanged':True,'seedImportExecuted':False}
(ROOT/'docs/saved-looks-activation-2026-10-22.json').write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(record,ensure_ascii=False))
