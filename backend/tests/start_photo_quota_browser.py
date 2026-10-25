"""Isolated local UI fixture with a fake image provider, never Google."""
from datetime import datetime
import os
from pathlib import Path
import sys
from sqlalchemy import create_engine,text
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
for line in (ROOT/'.env').read_text().splitlines():
    if '=' in line and not line.lstrip().startswith('#'):
        key,value=line.split('=',1)
        if key in ('POSTGRES_USER','POSTGRES_PASSWORD','POSTGRES_PORT'):
            os.environ[key]=value.strip().strip('"').strip("'")
name='kinu_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'_try_on_browser_check'
os.environ.update(DB_HOST='127.0.0.1',DB_PORT=os.environ.get('POSTGRES_PORT','55432'),POSTGRES_DB=name)
from app.database import database_url
with create_engine(database_url().set(database='postgres'),isolation_level='AUTOCOMMIT').connect() as conn:conn.execute(text('CREATE DATABASE '+name))
from alembic import command
from alembic.config import Config
command.upgrade(Config(str(ROOT/'alembic.ini')),'0016_website_quota')
from tests.try_on_browser_server import app
os.environ['TRY_ON_PUBLIC_BASE_URL']='http://127.0.0.1:8020'
from fastapi.middleware.cors import CORSMiddleware
app.add_middleware(CORSMiddleware,allow_origins=['http://127.0.0.1:5180'],allow_methods=['GET','POST','PUT','DELETE','OPTIONS'],allow_headers=['authorization','idempotency-key','content-type'])
import uvicorn
uvicorn.run(app,host='127.0.0.1',port=8020,access_log=False)
