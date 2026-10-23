"""Local-only collection acceptance; synthetic member and separate PostgreSQL DB."""
import json
import os
from pathlib import Path
import tempfile
from fastapi import HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from app.database import get_engine
from app.main import create_app

root=Path(__file__).resolve().parents[1]
for line in (root/'.env').read_text().splitlines():
    if '=' in line and not line.lstrip().startswith('#'):
        key,value=line.split('=',1)
        if key in ('POSTGRES_USER','POSTGRES_PASSWORD','POSTGRES_PORT'):
            os.environ[key]=value.strip().strip('"').strip("'")
os.environ.update(POSTGRES_DB=json.loads((root/'docs/saved-looks-acceptance-2026-10-22.json').read_text())['database'],
 DB_HOST='127.0.0.1',DB_PORT=os.environ.get('POSTGRES_PORT','55432'),TRY_ON_ENABLED='false',
 RETENTION_DIRECTORY=tempfile.mkdtemp(prefix='kinu-looks-browser-retention-'))
assert os.environ['POSTGRES_DB'].endswith('_looks_check')
engine=get_engine()
# Populate approved preview IDs/images only inside the acceptance DB.
from app.import_outfit_catalog import import_catalog
catalog=root.parent/'material-previews/outfit-previews-v1/outfit-preview-manifest.json'
import_catalog(engine,json.loads(catalog.read_text()),json.loads((root/'data/catalog/outfit-inventory-2026-10-22.json').read_text()),actor='looks-browser-fixture')
def identity(token):
    if token!='look-owner':raise HTTPException(401,'Synthetic identity only')
    return {'sub':token,'email_verified':True,'email':'look-owner@example.invalid'}
app=create_app(engine=engine,identity_verifier=identity)
app.add_middleware(CORSMiddleware,allow_origins=['http://127.0.0.1:5177'],allow_methods=['GET','POST','DELETE','OPTIONS'],allow_headers=['authorization','idempotency-key','content-type'])
