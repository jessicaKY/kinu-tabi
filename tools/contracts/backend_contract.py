"""Run inside the isolated app container on a new PostgreSQL 16 cluster."""
import json
import os
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.database import get_engine
from app.main import JAPAN, create_app
from tests import verify_core_journey as journey

OUT = Path('/results')


def save(name, value):
    (OUT / name).write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')


def booking_schema(spec):
    operations = {}
    definitions = {}
    schemas = spec['components']['schemas']

    def collect(node):
        if isinstance(node, list):
            for child in node:
                collect(child)
        if isinstance(node, dict):
            if '$ref' in node:
                name = node['$ref'].split('/')[-1]
                if name not in definitions:
                    definitions[name] = schemas[name]
                    collect(definitions[name])
            for child in node.values():
                collect(child)

    for path in ['/api/booking-drafts', '/api/pricing/quote', '/api/availability/holds', '/api/bookings']:
        op = spec['paths'][path]['post']
        request = op['requestBody']
        collect(request)
        operations['POST ' + path] = {'body': request, 'parameters': op.get('parameters', [])}
        collect(operations['POST ' + path]['parameters'])
    return {'operations': operations, 'schemas': definitions}


def main():
    if os.environ.get('DATABASE_URL') != 'postgresql+psycopg://fixture@/phase2a_core_journey_check?host=/sock':
        raise RuntimeError('Only the disposable Unix-socket cluster is supported')
    engine = get_engine()
    with engine.connect() as conn:
        db, address, existing = conn.execute(text(
            "select current_database(), inet_server_addr(), to_regclass('public.alembic_version')"
        )).one()
        assert (db, address, existing) == ('phase2a_core_journey_check', None, None)
    command.upgrade(Config('/app/alembic.ini'), 'head')
    with engine.connect() as conn:
        head = conn.execute(text('select version_num from alembic_version')).scalar_one()
    print('Migrated empty socket-only cluster to', head, flush=True)

    # Exercise the tracked integration journey with its injected bank, identity and SMTP.
    # Retain its real serialized quote (including the fixture clock) for the React consumer.
    class CaptureQuote(TestClient):
        def request(self, method, url, **kwargs):
            res = super().request(method, url, **kwargs)
            if method == 'POST' and url == '/api/pricing/quote' and res.status_code == 200:
                save('quote.json', {'body': res.json()['data'], 'nowMs': self.app.state.clock().timestamp() * 1000})
            return res

    with patch.object(journey, 'TestClient', CaptureQuote):
        journey.main()

    app = create_app(engine, lambda: datetime(2026, 10, 21, 8, tzinfo=JAPAN),
                     lambda token: {'sub': 'phase2a-member', 'email': 'member@example.invalid',
                                    'email_verified': token == 'verified'})
    save('booking-openapi.json', booking_schema(app.openapi()))
    with TestClient(app) as client:
        def rejection(response, status, code):
            assert response.status_code == status, (response.status_code, response.text[:500])
            error = response.json()['error']
            assert error['code'] == code and isinstance(error['message'], str) and error['message']
            return error

        rejection(client.get('/api/account'), 401, 'UNAUTHENTICATED')
        rejection(client.get('/api/account', headers={'Authorization': 'Bearer unverified'}), 403, 'EMAIL_NOT_VERIFIED')
        auth = {'Authorization': 'Bearer verified'}
        member = client.get('/api/account', headers=auth)
        assert member.status_code == 200 and member.json()['data']['emailVerified'] is True
        invalid = rejection(client.post('/api/pricing/quote', headers=auth,
                                        json={'draft_id':'synthetic', 'version':1}), 422, 'INVALID_QUERY')
        assert any(item['field'].endswith('.draftId') for item in invalid['details'])
        disabled = client.get('/api/try-on/garments')
        rejection(disabled, 404, 'NOT_FOUND')
        catalog = client.get('/api/stores')
        assert catalog.status_code == 200 and len(catalog.json()['data']) > 0
        save('stores.json', catalog.json())
    # Enable only the local feature gate. Session creation exercises real SQL;
    # photo processing and the provider worker are outside this contract.
    with patch.dict(os.environ, {'TRY_ON_ENABLED':'true'}), patch('app.try_on.enabled', return_value=True):
        ai_app = create_app(engine, identity_verifier=lambda _: {'sub':'phase2a-ai','email_verified':True})
        with TestClient(ai_app) as client:
            body = {'planId':'plan-classic','participantId':'solo',
                    'consent':{'accepted':False,'version':'2026-10-22','role':'MALE'}}
            denied = client.post('/api/try-on/sessions', json=body, headers=auth)
            assert denied.status_code == 422 and denied.json()['error']['message']
            body['consent']['accepted'] = True
            created = client.post('/api/try-on/sessions', json=body, headers=auth)
            assert created.status_code == 200, created.text[:300]
            session_id = created.json()['data']['sessionId']
            listed = client.get('/api/try-on/sessions?planId=plan-classic',headers=auth)
            assert any(item['sessionId'] == session_id for item in listed.json()['data'])
    engine.dispose()
    print('Account 200/401/403, request field rename -> 422, disabled AI -> 404, mocked AI consent/create/read, actual catalog response passed')


if __name__ == '__main__':
    main()
