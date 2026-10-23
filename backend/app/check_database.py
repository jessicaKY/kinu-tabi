"""Read-only connectivity and migration check: python -m app.check_database."""
from sqlalchemy import inspect, text
from app.database import get_engine

EXPECTED_TABLES = {
    'stores', 'kimonos', 'belts', 'photography_options', 'plans', 'plan_stores',
    'photography_option_stores', 'plan_belts', 'plan_photography_options',
    'kimono_inventory', 'belt_inventory', 'slots',
    'booking_drafts', 'pricing_quotes', 'resource_holds', 'hold_items',
    'payment_orders', 'bookings', 'payment_events',
    'staff_grants', 'operation_audits', 'booking_cancellations', 'refunds',
    'booking_tickets', 'booking_checkins', 'notification_jobs',
    'inventory_units','unit_allocations','rental_records',
    'member_profiles','account_deletions',
    'saved_looks','saved_look_requests',
}


def main():
    engine = get_engine()
    missing = EXPECTED_TABLES - set(inspect(engine).get_table_names())
    if missing:
        raise SystemExit('缺少資料表：' + ', '.join(sorted(missing)))
    with engine.connect() as conn:
        revision = conn.execute(text('SELECT version_num FROM alembic_version')).scalar_one()
        print('資料庫連線正常；migration：' + revision)
        for name in sorted(EXPECTED_TABLES):
            # Names come from a fixed allowlist, never user input.
            count = conn.execute(text(f'SELECT count(*) FROM {name}')).scalar_one()
            print(f'{name}: {count} 筆')


if __name__ == '__main__':
    main()
