"""Constraint checks in an isolated *_schema_check database; all fixture writes roll back."""
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from app.database import get_engine
from app.check_database import EXPECTED_TABLES
from sqlalchemy import inspect


def main():
    engine = get_engine()
    with engine.connect() as conn:
        database = conn.execute(text('SELECT current_database()')).scalar_one()
        assert database.endswith('_schema_check'), 'Tests require an isolated schema-check database'
        conn.rollback()
        assert EXPECTED_TABLES <= set(inspect(conn).get_table_names())
        assert all(conn.execute(text(f'SELECT count(*) FROM {name}')).scalar_one() == 0
                   for name in EXPECTED_TABLES), 'Use an empty, isolated schema-check database'
        conn.rollback()
        with conn.begin() as outer:
            def execute(sql):
                return conn.execute(text(sql))

            passed = 0

            def rejects(sql):
                nonlocal passed
                savepoint = conn.begin_nested()
                try:
                    execute(sql)
                except IntegrityError:
                    passed += 1
                    savepoint.rollback()
                else:
                    savepoint.rollback()
                    raise AssertionError('Database accepted invalid data: ' + sql)

            execute("""INSERT INTO stores (id,name,city,postal_code,address,transport,
                opening_time,closing_time,last_dressing_time,return_deadline,hours)
                VALUES ('s','測試門市','tokyo','111-0034','測試地址','步行',
                '09:00','18:00','16:00','17:30','09:00–18:00')""")
            execute("INSERT INTO kimonos (id,name,gender,color,image_url,is_active) VALUES ('k','測試和服','FEMALE','粉',NULL,true)")
            execute("INSERT INTO belts (id,name,color,image_url,price_twd,is_active) VALUES ('b','測試腰帶','白',NULL,300,true)")
            execute("INSERT INTO kimono_inventory VALUES ('s','k',3)")
            execute("INSERT INTO belt_inventory VALUES ('s','b',3)")
            rejects("INSERT INTO kimonos (id,name,gender,color) VALUES ('bad','和服','UNKNOWN','藍')")
            rejects("INSERT INTO belts (id,name,color,price_twd) VALUES ('bad','腰帶','白',-1)")
            rejects("UPDATE kimono_inventory SET quantity=-1 WHERE store_id='s'")
            rejects("UPDATE belt_inventory SET quantity=-1 WHERE store_id='s'")
            rejects("INSERT INTO kimono_inventory VALUES ('s','missing',1)")
            rejects("INSERT INTO belt_inventory VALUES ('missing','b',1)")
            rejects("INSERT INTO kimono_inventory VALUES ('s','k',3)")
            execute("INSERT INTO slots (id,store_id,date,start_time,capacity,is_active) VALUES ('t','s','2030-01-01','09:00',6,true)")
            rejects("INSERT INTO slots (id,store_id,date,start_time,capacity) VALUES ('t2','s','2030-01-01','09:00',6)")
            rejects("UPDATE slots SET capacity=-1 WHERE id='t'")
            rejects("UPDATE slots SET photography_capacity=-1 WHERE id='t'")
            rejects("UPDATE stores SET last_dressing_time='19:00' WHERE id='s'")
            rejects("""INSERT INTO photography_options
                (id,name,description,booking_mode,is_active)
                VALUES ('bad','未定價線上攝影','測試','ONLINE',true)""")
            execute("""INSERT INTO photography_options
                (id,name,description,booking_mode,is_active)
                VALUES ('onsite','現場洽詢','未定價','ON_SITE_ONLY',true)""")
            execute("""INSERT INTO plans
                (id,name,kind,description,participant_count,kimono_count,max_participants,
                price_twd,pricing_unit,additional_guest_price_twd)
                VALUES ('p','情侶方案','COUPLE','測試',2,2,3,22000,'PER_PACKAGE',7000)""")
            assert execute("SELECT currency FROM plans WHERE id='p'").scalar_one() == 'TWD'
            execute("UPDATE plans SET currency='TWD' WHERE id='p'")
            rejects("UPDATE plans SET participant_count=1,kimono_count=1 WHERE id='p'")
            rejects("UPDATE plans SET kimono_count=1 WHERE id='p'")
            rejects("UPDATE plans SET currency='JPY' WHERE id='p'")
            rejects("UPDATE plans SET currency='USD' WHERE id='p'")
            rejects("UPDATE plans SET price_twd=-1 WHERE id='p'")
            rejects("UPDATE plans SET additional_guest_price_twd=-1 WHERE id='p'")
            rejects("UPDATE plans SET photography_refund_amount=22001 WHERE id='p'")
            execute("INSERT INTO plan_belts VALUES ('p','b',true)")
            rejects("INSERT INTO plan_belts VALUES ('p','b',false)")
            rejects("INSERT INTO plan_stores VALUES ('p','missing')")
            outer.rollback()
        assert all(conn.execute(text(f'SELECT count(*) FROM {name}')).scalar_one() == 0
                   for name in EXPECTED_TABLES), 'Fixture writes escaped rollback'
        print(f'PASS: {len(EXPECTED_TABLES)} application tables; {passed} invalid writes rejected; TWD accepted, JPY/USD rejected; all fixture writes rolled back.')


if __name__ == '__main__':
    main()
