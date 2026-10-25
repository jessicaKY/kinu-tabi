"""Real PostgreSQL API tests, only in an empty *_api_schema_check database."""
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.database import get_engine
from app.main import DB, JAPAN, create_app
from app.seed_database import TABLE_ORDER, import_seeds, load_seeds


def main():
    engine = get_engine()
    with engine.connect() as conn:
        assert conn.execute(text('SELECT current_database()')).scalar_one().endswith('_api_schema_check')
        assert all(conn.execute(text(f'SELECT count(*) FROM {name}')).scalar_one() == 0 for name in TABLE_ORDER)
    seeds = load_seeds(Path('/app/data/seeds'))
    first_day = min(date.fromisoformat(r['date']) for r in seeds['slots'])
    import_seeds(engine, seeds, first_day)
    clock = [datetime.combine(first_day, datetime.min.time(), JAPAN).replace(hour=8)]
    app = create_app(engine=engine, clock=lambda: clock[0])

    @app.get('/_test/read-only')
    def probe(conn: DB):
        conn.execute(text("UPDATE plans SET price_twd=1 WHERE id='plan-classic'"))
        return {'unexpected': 'write succeeded'}

    checks = 0
    with TestClient(app) as client:
        def get(path, expected=200):
            nonlocal checks
            result = client.get(path)
            assert result.status_code == expected, (path, result.status_code, result.text)
            checks += 1
            return result.json()

        assert get('/api/health')['meta']['capabilities']['booking'] is True
        assert len(get('/api/stores')['data']) == 2
        assert len(get('/api/stores?city=tokyo')['data']) == 1
        store = get('/api/stores/store-tokyo-asakusa')['data']
        assert store['lastDressingTime'] == '16:00' and store['timezone'] == 'Asia/Tokyo'
        assert store['sourceUrl'].startswith('https://ewha-yifu.com/') and store['isDemo']
        assert len(get('/api/plans')['data']) == 3
        assert len(get('/api/plans?city=kyoto')['data']) == 3
        assert len(get('/api/plans?storeId=store-tokyo-asakusa&kind=COUPLE')['data']) == 1
        assert get('/api/plans?city=tokyo&storeId=store-kyoto-gion')['data'] == []
        assert len(get('/api/plans?keyword=經典')['data']) == 1
        assert get('/api/plans?keyword=%25%27%20OR%201%3D1--')['data'] == []
        outdoor = get('/api/plans/plan-outdoor')['data']
        assert outdoor['priceTwd'] == 15000 and outdoor['currency'] == 'TWD'
        assert outdoor['includedPhotographyOptionIds'] == ['photo-outdoor']
        assert outdoor['optionalPhotographyOptionIds'] == []
        assert len(outdoor['storeIds']) == 2 and outdoor['cities'] == ['kyoto', 'tokyo']
        assert get('/api/plans/plan-couple')['data']['participantCount'] == 2
        assert len(get('/api/kimonos')['data']) == 6
        assert len(get('/api/kimonos?gender=FEMALE&storeId=store-tokyo-asakusa')['data']) == 3
        assert len(get('/api/kimonos?gender=MALE')['data']) == 3
        assert get('/api/kimonos/kimono-female-01')['data']['imageUrl'] is None
        assert len(get('/api/belts')['data']) == 3
        assert get('/api/belts?kimonoId=kimono-male-01')['data'] == []
        assert len(get('/api/belts?kimonoId=kimono-female-01&storeId=store-kyoto-gion')['data']) == 3
        assert get('/api/accessories?category=BELT')['data'] == get('/api/belts')['data']
        photos = get('/api/photography-options?storeId=store-kyoto-gion')['data']
        assert len(photos) == 3
        studio = next(r for r in photos if r['id'] == 'photo-studio')
        assert studio['priceTwd'] is None and studio['bookingMode'] == 'ON_SITE_ONLY'
        assert next(r for r in photos if r['id'] == 'photo-outdoor')['pricingUnit'] == 'PER_BOOKING'

        path = f'/api/stores/store-tokyo-asakusa/availability?from={first_day}&to={first_day}&partySize=3'
        schedule = get(path)
        assert len(schedule['data']) == 15
        assert schedule['meta']['availabilityType'] == 'LIVE_HOLD_AVAILABILITY'
        assert all(r['remainingCapacity'] == 6 and r['bookingEnabled'] for r in schedule['data'])
        assert schedule['data'][0]['startTime'] == '09:00' and schedule['data'][-1]['startTime'] == '16:00'
        kyoto = get(path.replace('store-tokyo-asakusa', 'store-kyoto-gion'))
        assert len(kyoto['data']) == 14 and kyoto['data'][-1]['startTime'] == '15:30'
        assert len(get('/api/stores/store-tokyo-asakusa/availability')['data']) == 450
        assert get('/api/stores/store-tokyo-asakusa/availability?from=2020-01-01&to=2020-01-01')['data'] == []
        get(path.replace('partySize=3', 'partySize=4'), 422)
        get(path.replace('partySize=3', 'partySize=0'), 422)
        get('/api/stores/store-tokyo-asakusa/availability?from=invalid', 422)
        get(f'/api/stores/store-tokyo-asakusa/availability?from={first_day}&to={first_day-timedelta(days=1)}', 422)
        get(f'/api/stores/store-tokyo-asakusa/availability?from={first_day}&to={first_day+timedelta(days=30)}', 422)
        for path_ in ('/api/stores/missing', '/api/plans/missing', '/api/kimonos/missing',
                      '/api/kimonos?storeId=missing', '/api/belts?kimonoId=missing',
                      '/api/photography-options?storeId=missing', '/api/stores/missing/availability'):
            assert get(path_, 404)['error']['code'] == 'NOT_FOUND'
        get('/api/stores?city=unknown', 422)
        get('/api/kimonos?gender=UNKNOWN', 422)
        get('/api/accessories?category=BAG', 422)
        assert client.post('/api/plans', json={}).status_code == 405
        assert client.post('/api/bookings', json={}).status_code == 401
        assert get('/_test/read-only', 503)['error']['code'] == 'DATABASE_UNAVAILABLE'

        # Changes through an external DB connection must appear, proving these are DB reads.
        with engine.begin() as conn:
            conn.execute(text("UPDATE plans SET price_twd=5200 WHERE id='plan-classic'"))
            conn.execute(text("UPDATE belts SET is_active=false WHERE id='belt-red'"))
            conn.execute(text("UPDATE slots SET capacity=0 WHERE store_id='store-tokyo-asakusa' AND start_time='09:00'"))
            conn.execute(text("UPDATE slots SET is_active=false WHERE store_id='store-tokyo-asakusa' AND start_time='09:30'"))
        assert get('/api/plans/plan-classic')['data']['priceTwd'] == 5200
        assert len(get('/api/belts')['data']) == 2
        assert 'belt-red' not in get('/api/plans/plan-classic')['data']['optionalBeltIds']
        assert len(get(path)['data']) == 13
        clock[0] = clock[0].replace(hour=10, minute=15)
        assert len(get(path)['data']) == 12
        with engine.begin() as conn:
            conn.execute(text('UPDATE stores SET special_closures=ARRAY[:day]::date[] WHERE id=:id'),
                         {'day': first_day, 'id': 'store-tokyo-asakusa'})
        assert get(path)['data'] == []
        with engine.begin() as conn:
            conn.execute(text("UPDATE stores SET is_active=false WHERE id='store-kyoto-gion'"))
        assert len(get('/api/stores')['data']) == 1
        assert get('/api/plans?city=kyoto')['data'] == []
        get('/api/stores/store-kyoto-gion', 404)

        allowed = client.options('/api/plans', headers={'Origin': 'http://127.0.0.1:5173',
                                 'Access-Control-Request-Method': 'GET'})
        assert allowed.status_code == 200
        assert allowed.headers['access-control-allow-origin'] == 'http://127.0.0.1:5173'
        rejected = client.options('/api/plans', headers={'Origin': 'https://untrusted.example',
                                  'Access-Control-Request-Method': 'GET'})
        assert rejected.status_code == 400 and 'access-control-allow-origin' not in rejected.headers
        assert client.get('/docs').status_code == 200
        assert '/api/plans' in get('/openapi.json')['paths']
    print(f'PASS: {checks} HTTP checks plus CORS, read-only enforcement, database updates, disabled catalog data, Japan time, capacity/closure filtering and unsupported mutations. Development DB untouched.')


if __name__ == '__main__':
    main()
