"""Explicit localhost-only synthetic browser fixture. Never contacts Google."""
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime
from io import BytesIO
import os
from pathlib import Path
import secrets
import tempfile

from fastapi import HTTPException
from fastapi.middleware.cors import CORSMiddleware
from PIL import Image, ImageDraw
from sqlalchemy import text

root = Path(__file__).resolve().parents[1]
assert os.environ.get('POSTGRES_DB', '').endswith('_try_on_browser_check')
os.environ.update(TRY_ON_ENABLED='true', GOOGLE_CLOUD_PROJECT='synthetic-browser-no-google',
                  GOOGLE_CLOUD_LOCATION='us-central1', TRY_ON_MEDIA_SECRET=secrets.token_hex(32),
                  TRY_ON_PUBLIC_BASE_URL='http://127.0.0.1:8016',
                  TRY_ON_ASSET_DIRECTORY=str(root / 'data/try-on-assets'),
                  TRY_ON_DIRECTORY=tempfile.mkdtemp(prefix='kinu-ai-browser-'),
                  RETENTION_DIRECTORY=tempfile.mkdtemp(prefix='kinu-ai-browser-retention-'))

from app.database import get_engine
from app.main import JAPAN, create_app
from app.seed_database import import_seeds, load_seeds
from app.try_on_worker import run_one, sweep
from app.virtual_try_on import GeneratedImage

engine = get_engine()
with engine.connect() as conn:
    assert conn.execute(text('SELECT current_database()')).scalar_one().endswith('_try_on_browser_check')
    empty = conn.execute(text('SELECT count(*) FROM plans')).scalar_one() == 0
if empty:
    import_seeds(engine, load_seeds(root / 'data/seeds'), datetime.now(JAPAN).date())

class FakeProvider:
    calls = 0
    def generate(self, person, garment):
        self.calls += 1
        picture = Image.new('RGB', (600, 800), '#dce5df')
        ImageDraw.Draw(picture).text((40, 340), 'BROWSER TEST RESULT\nSYNTHETIC - NO GOOGLE CALL', fill='#183e32', font_size=24)
        result = BytesIO()
        picture.save(result, 'PNG')
        return GeneratedImage(result.getvalue(), 'image/png')

provider = FakeProvider()

def identity(token):
    if token not in ('try-on-browser-owner', 'try-on-browser-other'):
        raise HTTPException(401, 'Synthetic acceptance identity required')
    return {'sub': token, 'email_verified': True, 'email': token + '@example.invalid'}

app = create_app(engine=engine, identity_verifier=identity)
base_lifespan = app.router.lifespan_context

@asynccontextmanager
async def lifespan(application):
    async with base_lifespan(application):
        async def loop():
            while True:
                await asyncio.sleep(1)
                await asyncio.to_thread(run_one, engine, provider)
        task = asyncio.create_task(loop())
        try:
            yield
        finally:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

app.router.lifespan_context = lifespan
app.add_middleware(CORSMiddleware, allow_origins=['http://127.0.0.1:5176'],
                   allow_methods=['GET', 'POST', 'PUT', 'DELETE', 'OPTIONS'],
                   allow_headers=['authorization', 'idempotency-key', 'content-type'])

@app.get('/__acceptance/evidence')
def evidence():
    with engine.connect() as conn:
        rows = [dict(row) for row in conn.execute(text(
            'SELECT id,status,owner_uid FROM ai_try_on.jobs ORDER BY created_at')).mappings()]
    return {'fakeProviderCalls': provider.calls, 'googleCalls': 0, 'jobs': rows}
