"""Create a fresh local test DB then run the complete Try-On regression."""
from datetime import datetime
import os
from pathlib import Path
import sys
from sqlalchemy import create_engine,text
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
for line in (ROOT/'.env').read_text().splitlines():
    if '=' in line and not line.lstrip().startswith('#'):
        key,value=line.split('=',1)
        if key in ('POSTGRES_USER','POSTGRES_PASSWORD','POSTGRES_PORT'):
            os.environ[key]=value.strip().strip('"').strip("'")
suffix='_mcp_try_on_check' if '--mcp' in sys.argv else '_try_on_check'
name='kinu_'+datetime.now().strftime('%Y%m%d_%H%M%S')+suffix
os.environ.update(DB_HOST='127.0.0.1',DB_PORT=os.environ.get('POSTGRES_PORT','55432'),POSTGRES_DB=name)
from app.database import database_url
with create_engine(database_url().set(database='postgres'),isolation_level='AUTOCOMMIT').connect() as conn:
    conn.execute(text('CREATE DATABASE '+name))
if '--mcp' in sys.argv:
    from verify_mcp_try_on import main
else:
    from verify_try_on import main
main()
print('Isolated DB: '+name)
