"""New six-SKU catalog, one unit per store, and no same-day reuse; isolated DB only."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
import tempfile
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.database import get_engine
from app.import_outfit_catalog import import_catalog
from app.main import JAPAN, create_app
from app.seed_database import import_seeds, load_seeds
from tests.verify_lifecycle import Bank


def main():
    engine = get_engine()
    with engine.connect() as conn:
        assert conn.execute(text('SELECT current_database()')).scalar_one().endswith('_outfit_catalog_check')
        assert conn.execute(text('SELECT count(*) FROM stores')).scalar_one() == 0
    seed = load_seeds(Path('/app/data/seeds'))
    first = min(date.fromisoformat(s['date']) for s in seed['slots'])
    import_seeds(engine, seed, first)
    manifest = json.loads(Path('/catalog/outfit-preview-manifest.json').read_text())
    inventory = json.loads(Path('/catalog/outfit-inventory-2026-10-22.json').read_text())
    day = first + timedelta(days=5)
    clock = [datetime.combine(first, datetime.min.time(), JAPAN).replace(hour=8)]
    os.environ['RETENTION_DIRECTORY'] = tempfile.mkdtemp(prefix='outfit-test-')
    os.environ['VOUCHER_SIGNING_SECRET'] = 'isolated-outfit-test-signing-key-over-32-chars'
    bank = Bank()
    app = create_app(engine, lambda: clock[0], lambda token: {'sub': token, 'email_verified': True, 'email': token+'@example.invalid'}, bank)
    checks = []

    def ok(label, condition=True):
        assert condition, label
        checks.append(label)

    def fingerprint(table):
        with engine.connect() as conn:
            return conn.execute(text(f"SELECT md5(coalesce(string_agg(row_to_json(t)::text,'' ORDER BY row_to_json(t)::text),'')) FROM {table} t")).scalar_one()

    with TestClient(app) as client:
        def call(method, path, body=None, uid='owner', expected=200, key=None):
            result = client.request(method, path, json=body, headers={'Authorization': 'Bearer '+uid, 'Idempotency-Key': key or str(uuid.uuid4())})
            assert result.status_code == expected, (path, result.status_code, result.text)
            return result.json().get('data')

        def draft(kimono, store='store-tokyo-asakusa', when=day, uid='owner', participants=None):
            item = next((x for x in manifest['items'] if x['proposedNewKimonoId'] == kimono), None)
            role = item['role'] if item else 'FEMALE'
            slot = next(s for s in seed['slots'] if s['storeId'] == store and s['date'] == str(when) and s['startTime'] == '10:00')
            body = {'planId': 'plan-classic', 'city': 'tokyo' if 'tokyo' in store else 'kyoto', 'storeId': store,
                    'date': str(when), 'slot': slot['id'], 'participants': participants or [{'participantId': 'g', 'role': role, 'kimonoId': kimono, 'beltId': None}],
                    'photography': False, 'name': 'Fixture', 'email': 'outfit@example.invalid', 'phone': '+886900000000', 'acceptedPolicy': True}
            saved = call('POST', '/api/booking-drafts', body, uid)
            quote = call('POST', '/api/pricing/quote', saved, uid)
            return body, saved, quote

        def hold(saved, quote, uid='owner', expected=200, key=None):
            return call('POST', '/api/availability/holds', {'draftId': saved['draftId'], 'quoteToken': quote['quoteToken']}, uid, expected, key)

        def pay(body, saved, quote):
            held = hold(saved, quote)
            order = call('POST', '/api/bookings', {'holdId': held['holdId'], 'quoteToken': quote['quoteToken'], 'prime': 'test-bank-only',
                'contact': {k: body[k] for k in ['name', 'email', 'phone']}, 'cancellationPolicyVersion': '2026-10-19', 'acceptedCancellationPolicy': True})
            assert order['bookingNo']
            return order, call('GET', '/api/bookings/'+order['bookingNo'])

        # Preserve an existing order/quote/allocation, not just empty tables.
        old_order, old_booking = pay(*draft('kimono-female-01', when=day+timedelta(days=3)))
        protected = {name: fingerprint(name) for name in ['bookings', 'payment_orders', 'pricing_quotes', 'resource_holds', 'hold_items', 'unit_allocations', 'kimono_inventory']}
        bad = deepcopy(inventory)
        bad['stock'][0]['storeId'] = 'missing-store'
        try:
            import_catalog(engine, manifest, bad, actor='isolated-fixture')
        except ValueError:
            ok('invalid store rejected before any partial publication')
        else:
            raise AssertionError('Invalid config accepted')
        result = import_catalog(engine, manifest, inventory, actor='isolated-fixture')
        ok('six distinct new products and twelve independent units', result['productsCreated'] == 6 and result['unitsCreated'] == 12)
        for name in ['bookings', 'payment_orders', 'pricing_quotes', 'resource_holds', 'hold_items', 'unit_allocations']:
            ok('existing '+name+' remains byte-for-byte unchanged', fingerprint(name) == protected[name])
        with engine.connect() as conn:
            old_inventory = conn.execute(text("SELECT count(*) FROM kimono_inventory WHERE kimono_id LIKE 'kimono-%-0_' AND quantity=3")).scalar_one()
        ok('original 12 stock rows preserved, not reassigned', old_inventory == 12)
        replay = import_catalog(engine, manifest, inventory, actor='isolated-fixture')
        ok('reimport never duplicates product or stock', replay['productsCreated'] == replay['unitsCreated'] == replay['stockRowsCreated'] == 0)
        rows = call('GET', '/api/kimonos')
        ok('public catalog contains only six approved new SKUs', {r['id'] for r in rows} == {r['proposedNewKimonoId'] for r in manifest['items']})
        ok('outfit previews are separate from live AI garment images', all(r['outfitPreviewUrl'].endswith('.png') and r['imageUrl'] is None for r in rows))
        for item in manifest['items']:
            identifier = item['proposedNewKimonoId']
            body, saved, quote = draft(identifier)
            ok(item['referenceId']+' correct TWD quote', quote['currency'] == 'TWD' and quote['total'] == 12000)
            held = hold(saved, quote)
            restored = call('GET', '/api/availability/holds/'+held['holdId'])
            ok(item['referenceId']+' restored same SKU/deadline', restored['draft']['participants'][0]['kimonoId'] == identifier and restored['expiresAt'] == held['expiresAt'])
            other_body, other_saved, other_quote = draft(identifier, uid='other')
            hold(other_saved, other_quote, uid='other', expected=409)
            ok(item['referenceId']+' single unit cannot be held twice')
            call('DELETE', '/api/availability/holds/'+held['holdId'])
        identifier = manifest['items'][0]['proposedNewKimonoId']
        fixtures = [draft(identifier, uid='race-'+str(n))[1:] for n in range(6)]
        with ThreadPoolExecutor(max_workers=6) as pool:
            statuses = list(pool.map(lambda f: client.post('/api/availability/holds', json={'draftId': f[1][0]['draftId'], 'quoteToken': f[1][1]['quoteToken']}, headers={'Authorization':'Bearer race-'+str(f[0]), 'Idempotency-Key':str(uuid.uuid4())}).status_code, enumerate(fixtures)))
        ok('six simultaneous requests compete for exactly one unit', statuses.count(200) == 1 and statuses.count(409) == 5)
        ky_body, ky_saved, ky_quote = draft(identifier, store='store-kyoto-gion')
        ky_hold = hold(ky_saved, ky_quote)
        ok('other store has its own one unit', ky_hold['status'] == 'HELD')
        call('DELETE', '/api/availability/holds/'+ky_hold['holdId'])
        with engine.begin() as conn:
            conn.execute(text("UPDATE resource_holds SET status='RELEASED' WHERE status='HELD'"))
            conn.execute(text("INSERT INTO staff_grants VALUES ('admin','store-tokyo-asakusa','ADMIN',true,true)"))

        # A one-unit garment stays unavailable all day, even after cleaning.
        order, booking = pay(*draft(identifier))
        clock[0] = datetime.combine(day, datetime.min.time(), JAPAN).replace(hour=10)
        base = '/api/admin/bookings/'+order['bookingNo']
        call('POST', base+'/check-in', {'identityConfirmed':True}, uid='admin')
        voucher = call('GET', '/api/bookings/'+order['bookingNo']+'/voucher')
        call('POST', '/api/admin/vouchers/redeem', {'identityConfirmed':True,'bookingNo':order['bookingNo'],'qrPayload':voucher['qrPayload']}, uid='admin')
        rental = call('POST', base+'/rentals', {'inventoryIds':booking['inventoryIds']}, uid='admin')
        call('POST', '/api/admin/rentals/'+rental['rentalId']+'/return', {'returned':True}, uid='admin')
        unit = call('GET', '/api/admin/inventory/'+booking['inventoryIds'][0], uid='admin')
        ok('return goes into CLEANING and blocks same-day reuse', unit['status'] == 'CLEANING' and not unit['availableOnDate'])
        call('PATCH', '/api/admin/inventory/'+booking['inventoryIds'][0], {'status':'AVAILABLE','reason':'Fixture cleaning completed'}, uid='admin')
        unit = call('GET', '/api/admin/inventory/'+booking['inventoryIds'][0], uid='admin')
        ok('cleaning complete still cannot rent the same unit today', unit['status'] == 'AVAILABLE' and not unit['availableOnDate'])
        inv = call('GET', f'/api/stores/store-tokyo-asakusa/inventory?date={day}')
        ok('public availability also shows zero same-day stock', next(r['remainingQuantity'] for r in inv if r['resourceId'] == identifier) == 0)
        tomorrow = day+timedelta(days=1)
        body, saved, quote = draft(identifier, when=tomorrow)
        ok('cleaned unit can be reserved for the following day', hold(saved, quote)['status'] == 'HELD')
        ok('old booking is still readable after old SKU archived', call('GET', '/api/bookings/'+old_order['bookingNo'])['bookingNo'] == old_order['bookingNo'])
    print(str(len(checks))+' outfit-catalog checks passed; synthetic identity/bank only')
    for label in checks:
        print('PASS '+label)


if __name__ == '__main__':
    main()
