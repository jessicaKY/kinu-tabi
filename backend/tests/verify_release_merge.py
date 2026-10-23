"""Verify deployed-revision upgrade on a new isolated DB; never opens the live DB."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    for line in (ROOT / '.env').read_text().splitlines():
        if '=' in line and not line.lstrip().startswith('#'):
            key, value = line.split('=', 1)
            if key in ('POSTGRES_USER', 'POSTGRES_PASSWORD', 'POSTGRES_PORT'):
                os.environ[key] = value.strip().strip('"').strip("'")
    name = 'kinu_release_' + datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f') + '_merge_check'
    os.environ.update(POSTGRES_DB=name, DB_HOST='127.0.0.1',
                      DB_PORT=os.environ.get('POSTGRES_PORT', '55432'))
    from app.database import database_url, get_engine
    with create_engine(database_url().set(database='postgres'), isolation_level='AUTOCOMMIT').connect() as conn:
        conn.execute(text('CREATE DATABASE ' + name))
    config = Config(str(ROOT / 'alembic.ini'))
    command.upgrade(config, '0015_payment_environment')
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO kimonos(id,name,gender,color,is_active) VALUES ('release-fixture','Release fixture','MALE','blue',true)"))
        conn.execute(text("INSERT INTO ai_try_on.daily_usage(owner_uid,japan_date,used) VALUES ('release-fixture','2030-01-01',2)"))
        before = {table: dict(conn.execute(text('SELECT * FROM ' + table)).mappings().one())
                  for table in ('kimonos', 'ai_try_on.daily_usage')}
    command.upgrade(config, 'head')
    with engine.connect() as conn:
        assert conn.execute(text('SELECT version_num FROM alembic_version')).scalar_one() == '0017_merge_catalog_quota'
        for table, original in before.items():
            after = conn.execute(text('SELECT * FROM ' + table)).mappings().one()
            assert all(after[key] == value for key, value in original.items()), table + ' original values changed'
        assert conn.execute(text('SELECT outfit_previews FROM kimonos')).scalar_one() == []
        assert conn.execute(text('SELECT reserved FROM ai_try_on.daily_usage')).scalar_one() == 0
    print(json.dumps({'database': name, 'baseline': '0015_payment_environment',
                      'head': '0017_merge_catalog_quota', 'existingFixtureValuesPreserved': True,
                      'catalogAndQuotaColumnsPresent': True, 'liveDatabaseTouched': False}))


if __name__ == '__main__':
    main()
