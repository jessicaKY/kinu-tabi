"""Run booking regression against a fresh local database, never the live database."""
from datetime import datetime
import os
from pathlib import Path
import runpy
import sys
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
for line in (ROOT / '.env').read_text().splitlines():
    if '=' in line and not line.lstrip().startswith('#'):
        key, value = line.split('=', 1)
        if key in ('POSTGRES_USER', 'POSTGRES_PASSWORD', 'POSTGRES_PORT'):
            os.environ[key] = value.strip().strip('"').strip("'")
name = 'kinu_' + datetime.now().strftime('%Y%m%d_%H%M%S') + '_mcp_routes_step5_check'
os.environ.update(DB_HOST='127.0.0.1', DB_PORT=os.environ.get('POSTGRES_PORT', '55432'), POSTGRES_DB=name)
from app.database import database_url
with create_engine(database_url().set(database='postgres'), isolation_level='AUTOCOMMIT').connect() as conn:
    conn.execute(text('CREATE DATABASE ' + name))
from alembic import command
from alembic.config import Config
command.upgrade(Config(str(ROOT / 'alembic.ini')), 'head')
runpy.run_path(str(ROOT / 'tests/verify_booking.py'), run_name='__main__')
print('Isolated DB: ' + name)
