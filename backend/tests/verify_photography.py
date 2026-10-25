"""Photography names, snapshot prices and capacity checks in an isolated DB only."""
from datetime import date, datetime, timedelta
from pathlib import Path
import os
import tempfile
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import text
from app.database import get_engine
from app.main import JAPAN, create_app
from app.seed_database import import_seeds, load_seeds
from tests.verify_lifecycle import Bank


def main():
    engine = get_engine()
    with engine.connect() as conn:
        assert conn.execute(text('SELECT current_database()')).scalar_one().endswith('_photography_check')
        assert conn.execute(text('SELECT count(*) FROM stores')).scalar_one() == 0
    seeds = load_seeds(Path('/app/data/seeds'))
    first = min(date.fromisoformat(s['date']) for s in seeds['slots'])
    import_seeds(engine, seeds, first)
    day = first + timedelta(days=9)
    slot = next(s for s in seeds['slots'] if s['storeId'] == 'store-tokyo-asakusa' and s['date'] == str(day))
    now = datetime.combine(first, datetime.min.time(), JAPAN).replace(hour=8)
    os.environ['RETENTION_DIRECTORY'] = tempfile.mkdtemp(prefix='kinu-photo-test-')
    os.environ['VOUCHER_SIGNING_SECRET'] = 'isolated-photography-test-secret-over-32-chars'
    bank = Bank()
    app = create_app(engine, lambda: now,
                     lambda token: {'sub': token, 'email_verified': True, 'email': token+'@example.invalid'}, bank)
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO staff_grants VALUES ('admin','store-tokyo-asakusa','ADMIN',true,true)"))
    checks = []
    def ok(label, condition):
        assert condition, label
        checks.append(label)
    with TestClient(app) as client:
        def call(method, path, body=None, uid='owner', status=200):
            res = client.request(method, path, json=body, headers={
                'Authorization': 'Bearer '+uid, 'Idempotency-Key': str(uuid.uuid4())})
            assert res.status_code == status, (path, res.status_code, res.text)
            return res.json().get('data')
        def catalog(category, identifier, **patch):
            return call('PATCH', f'/api/admin/catalog/{category}/{identifier}', patch, uid='admin')
        def quote(photo=False, plan='plan-classic', belt=None):
            body = {'planId': plan, 'city': 'tokyo', 'storeId': slot['storeId'], 'date': str(day), 'slot': slot['id'],
                    'participants': [{'participantId': 'g', 'role': 'FEMALE', 'kimonoId': 'kimono-female-01', 'beltId': belt}],
                    'photography': photo, 'name': 'Fixture', 'email': 'fixture@example.invalid',
                    'phone': '+886900000000', 'acceptedPolicy': True}
            draft = call('POST', '/api/booking-drafts', body)
            quoted = call('POST', '/api/pricing/quote', draft)
            return body, draft, quoted
        def snapshot(q):
            with engine.connect() as conn:
                return conn.execute(text('SELECT snapshot FROM pricing_quotes WHERE id=:id'), {'id': q['quoteToken']}).scalar_one()
        def hold(d, q, status=200):
            return call('POST', '/api/availability/holds', {'draftId': d['draftId'], 'quoteToken': q['quoteToken']}, status=status)
        def photo_remaining():
            rows = call('GET', '/api/admin/slots?date='+str(day), uid='admin')
            return next(r['photographyRemaining'] for r in rows if r['slotId'] == slot['id'])
        def capacity(value):
            call('PATCH', '/api/admin/slots/'+slot['id'], {'photographyCapacity': value}, uid='admin')

        # Misleading labels must not become monetary category identifiers.
        catalog('plans', 'plan-classic', name='室外風格經典方案')
        catalog('accessories', 'belt-red', name='室外紅色腰帶')
        catalog('photography-options', 'photo-outdoor', name='旅程寫真')
        body, draft, q = quote(photo=True, belt='belt-red')
        old_snapshot = snapshot(q)
        ok('renamed optional photography total is NT15300', q['total'] == 15300)
        ok('refund uses photography price only, not plan or belt labels', old_snapshot['photographyRefundAmount'] == 3000)
        ok('photo-outdoor identity is saved independently of labels', old_snapshot['photographyOptionIds'] == ['photo-outdoor'])
        capacity(0)
        hold(draft, q, status=409)
        with engine.connect() as conn:
            ok('zero photography capacity rejects atomically', conn.execute(text('SELECT count(*) FROM resource_holds')).scalar_one() == 0)
        capacity(1)
        held = hold(draft, q)
        ok('renamed photography consumes its capacity', photo_remaining() == 0)
        _, other_draft, other_q = quote(photo=True)
        hold(other_draft, other_q, status=409)
        ok('second photography hold cannot oversell', photo_remaining() == 0)
        order = call('POST', '/api/bookings', {
            'holdId': held['holdId'], 'quoteToken': q['quoteToken'], 'prime': 'isolated-fixture-only',
            'contact': {k: body[k] for k in ['name', 'email', 'phone']},
            'cancellationPolicyVersion': '2026-10-19', 'acceptedCancellationPolicy': True})
        ok('only fake bank authorization used', order['paymentStatus'] == 'AUTHORIZED' and bank.payments == 1)
        catalog('photography-options', 'photo-outdoor', name='Travel Portrait', priceTwd=4500)
        ok('catalog repricing never rewrites original quote', snapshot(q) == old_snapshot)
        # Simulate an existing pre-change quote without the newly added identity field.
        with engine.begin() as conn:
            conn.execute(text("UPDATE pricing_quotes SET snapshot=snapshot-'photographyOptionIds' WHERE id=:id"), {'id': q['quoteToken']})
        ok('legacy quote still consumes photography capacity', photo_remaining() == 0)
        weather = call('POST', '/api/admin/bookings/'+order['bookingNo']+'/weather-cancellation',
                       {'confirmed': True, 'reason': 'isolated weather fixture'}, uid='admin')
        ok('weather refund keeps original NT3000 after rename and repricing', weather['refunds'][0]['amount'] == 3000)
        ok('weather cancellation releases photography capacity', photo_remaining() == 1)
        call('GET', '/api/bookings/'+order['bookingNo']+'/voucher')
        ok('weather preserves rental and valid ticket', weather['status'] == 'CONFIRMED' and len(weather['inventoryIds']) == 2)
        _, new_draft, new_q = quote(photo=True)
        ok('new optional quote uses current price NT4500', new_q['total'] == 16500 and snapshot(new_q)['photographyRefundAmount'] == 4500)
        second = hold(new_draft, new_q)
        call('DELETE', '/api/availability/holds/'+second['holdId'])

        capacity(0)
        _, plain_draft, plain_q = quote(belt='belt-red')
        ok('no-photo plan and belt labels cannot create photography refund', snapshot(plain_q)['photographyRefundAmount'] == 0 and snapshot(plain_q)['photographyOptionIds'] == [])
        plain_hold = hold(plain_draft, plain_q)
        ok('no-photo reservation ignores exhausted photography capacity', plain_hold['status'] == 'HELD')
        call('DELETE', '/api/availability/holds/'+plain_hold['holdId'])
        catalog('plans', 'plan-outdoor', name='旅程紀念方案')
        _, included_draft, included_q = quote(plan='plan-outdoor')
        ok('included photography uses package split without duplicate charge', included_q['total'] == 15000 and snapshot(included_q)['photographyRefundAmount'] == 3000)
        hold(included_draft, included_q, status=409)
        ok('included photography still checks exhausted capacity', photo_remaining() == 0)
        catalog('photography-options', 'photo-outdoor', priceTwd=0)
        _, free_draft, free_q = quote(photo=True)
        ok('zero-priced photography still has service identity', snapshot(free_q)['photographyRefundAmount'] == 0 and snapshot(free_q)['photographyOptionIds'] == ['photo-outdoor'])
        hold(free_draft, free_q, status=409)
        ok('zero-priced photography cannot bypass capacity checks', photo_remaining() == 0)
    print(f'{len(checks)} photography checks passed; isolated PostgreSQL, fake identity/bank, no external payment/refund calls')
    for label in checks:
        print('PASS '+label)


if __name__ == '__main__':
    main()
