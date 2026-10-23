"""Local-only browser acceptance fixture; never used by the production app."""
from datetime import datetime, timedelta
import json
import os
from pathlib import Path

from fastapi import HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.database import get_engine
from app.main import JAPAN, create_app
from app.seed_database import import_seeds, load_seeds

engine = get_engine()
with engine.connect() as conn:
    database = conn.execute(text('SELECT current_database()')).scalar_one()
    assert database.endswith('_step5_browser_check'), 'Dedicated acceptance DB required'
    empty = conn.execute(text('SELECT count(*) FROM stores')).scalar_one() == 0
if empty:
    import_seeds(engine, load_seeds(Path('/app/data/seeds')), datetime.now(JAPAN).date())
if os.environ.get('OUTFIT_CATALOG_ACCEPTANCE') == 'true':
    from app.import_outfit_catalog import import_catalog
    import_catalog(engine, json.loads(Path('/catalog/outfit-preview-manifest.json').read_text()),
                   json.loads(Path('/catalog/outfit-inventory-2026-10-22.json').read_text()), actor='isolated-browser-fixture')
if os.environ.get('BELT_CATALOG_ACCEPTANCE') == 'true':
    from app.import_belt_previews import import_previews
    import_previews(engine, json.loads(Path('/catalog/female-belt-combinations-v1.json').read_text()),
                    json.loads(Path('/catalog/female-belt-inventory-v1.json').read_text()), actor='isolated-browser-fixture')
offset = [timedelta()]


def clock_now():
    return datetime.now(JAPAN) + offset[0]


def identity(token):
    if token not in ('step5-browser-owner', 'step5-browser-other'):
        raise HTTPException(401, 'Only synthetic acceptance identities are allowed')
    return {'sub': token, 'email_verified': True, 'email': token + '@example.invalid'}


app = create_app(engine=engine, clock=clock_now, identity_verifier=identity)
app.add_middleware(CORSMiddleware, allow_origins=['http://127.0.0.1:5175'],
                   allow_methods=['GET', 'POST', 'PATCH', 'DELETE', 'OPTIONS'],
                   allow_headers=['authorization', 'idempotency-key', 'content-type'])


@app.middleware('http')
async def no_financial_actions(request, call_next):
    if request.url.path.startswith('/api/admin') or (request.method == 'POST' and request.url.path == '/api/bookings'):
        return JSONResponse({'error': {'message': 'Financial/admin actions are excluded from step 5 acceptance'}}, status_code=403)
    return await call_next(request)


@app.post('/__acceptance/advance')
def advance_clock():
    offset[0] += timedelta(minutes=11)
    return {'syntheticClock': clock_now().isoformat()}


@app.get('/__acceptance/evidence')
def evidence():
    with engine.connect() as conn:
        conn.execute(text('SET TRANSACTION READ ONLY'))
        counts = {name: conn.execute(text('SELECT count(*) FROM ' + name)).scalar_one()
                  for name in ('booking_drafts', 'pricing_quotes', 'resource_holds', 'hold_items', 'payment_orders', 'bookings')}
        holds = [dict(row) for row in conn.execute(text(
            'SELECT id,status,created_at,expires_at FROM resource_holds ORDER BY created_at')).mappings()]
    return {'database': database, 'counts': counts, 'holds': holds}
