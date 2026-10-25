"""Run only against an empty, isolated *_seed_schema_check database."""
from copy import deepcopy
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import text

from app.database import get_engine
from app.seed_database import TABLE_ORDER, import_seeds, load_seeds, prepare_records


def counts(engine):
    with engine.connect() as conn:
        return {name: conn.execute(text(f'SELECT count(*) FROM {name}')).scalar_one() for name in TABLE_ORDER}


def main():
    engine = get_engine()
    with engine.connect() as conn:
        name = conn.execute(text('SELECT current_database()')).scalar_one()
        assert name.endswith('_seed_schema_check'), 'Use an isolated seed test database'
    assert all(n == 0 for n in counts(engine).values()), 'Test database must be empty'
    data = load_seeds(Path('/app/data/seeds'))
    today = min(date.fromisoformat(r['date']) for r in data['slots'])

    # Failure after all other tables have been inserted must roll everything back.
    broken = deepcopy(data)
    broken['slots'][0]['unexpectedField'] = 'reject this'
    try:
        import_seeds(engine, broken, today)
    except ValueError as error:
        assert '不支援欄位' in str(error)
    else:
        raise AssertionError('Unknown fields should fail')
    assert all(n == 0 for n in counts(engine).values()), 'Partial import escaped rollback'

    broken = deepcopy(data)
    broken['inventory'][0]['itemId'] = 'missing-item'
    try:
        import_seeds(engine, broken, today)
    except ValueError:
        pass
    else:
        raise AssertionError('Invalid cross-file references should fail')
    assert all(n == 0 for n in counts(engine).values())

    broken = deepcopy(data)
    broken['plans'][0]['includedBeltIds'] = [data['belts'][0]['id']]
    try:
        import_seeds(engine, broken, today)
    except ValueError:
        pass
    else:
        raise AssertionError('A belt cannot be both included and optional')

    prepared, expired = prepare_records(data, today + timedelta(days=2))
    assert expired == 58 and len(prepared['slots']) == len(data['slots']) - 58
    try:
        prepare_records(data, today + timedelta(days=30))
    except ValueError:
        pass
    else:
        raise AssertionError('Expired slot fixtures must not be silently imported')

    first = import_seeds(engine, data, today)
    expected = dict(stores=2, kimonos=6, belts=3, photography_options=3, plans=3,
                    plan_stores=6, photography_option_stores=6, plan_belts=9,
                    plan_photography_options=5, kimono_inventory=12, belt_inventory=6,
                    slots=len(data['slots']))
    assert counts(engine) == expected
    assert all(first['tables'][name]['inserted'] == count for name, count in expected.items())
    with engine.begin() as conn:
        conn.execute(text('UPDATE kimono_inventory SET quantity=2'))
        conn.execute(text('UPDATE slots SET capacity=4, is_active=false'))
        conn.execute(text("UPDATE plans SET price_twd=5100 WHERE id='plan-classic'"))
        conn.execute(text("UPDATE plan_belts SET is_included=true WHERE plan_id='plan-classic'"))
    second = import_seeds(engine, data, today)
    assert all(row['inserted'] == 0 for row in second['tables'].values())
    assert counts(engine) == expected
    with engine.connect() as conn:
        assert conn.execute(text('SELECT bool_and(quantity=2) FROM kimono_inventory')).scalar_one()
        assert conn.execute(text('SELECT bool_and(capacity=4 AND NOT is_active) FROM slots')).scalar_one()
        assert conn.execute(text("SELECT price_twd FROM plans WHERE id='plan-classic'")).scalar_one() == 5100
        assert conn.execute(text("SELECT bool_and(is_included) FROM plan_belts WHERE plan_id='plan-classic'")).scalar_one()
        assert conn.execute(text("SELECT is_included FROM plan_photography_options WHERE plan_id='plan-outdoor' AND photography_option_id='photo-outdoor'")).scalar_one()
        assert conn.execute(text("SELECT price_twd IS NULL FROM photography_options WHERE id='photo-studio'")).scalar_one()
    print('PASS: cross-file mapping, 12 table counts, atomic rollback, invalid reference rejection, included/optional validation, expired-slot handling, repeated import and preservation of modified inventory/slots/prices/relations.')


if __name__ == '__main__':
    main()
