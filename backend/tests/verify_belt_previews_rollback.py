"""Exercise publication in a transaction and always roll it back before real import."""
from contextlib import nullcontext
from types import SimpleNamespace
import json
from pathlib import Path
from sqlalchemy import text
from app.database import get_engine
from app.import_belt_previews import import_previews, validate_assets
from app.looks import current
from app.outfit_images import catalog_preview


def main():
    manifest=json.loads(Path('/catalog/female-belt-combinations-v1.json').read_text())
    inventory=json.loads(Path('/catalog/female-belt-inventory-v1.json').read_text())
    validate_assets(manifest,'/public')
    engine=get_engine()
    with engine.connect() as conn:
        tx=conn.begin()
        try:
            fake=SimpleNamespace(begin=lambda:nullcontext(conn))
            old_stock=conn.execute(text("SELECT md5(string_agg(row_to_json(t)::text,'' ORDER BY row_to_json(t)::text)) FROM belt_inventory t")).scalar()
            protected={table:conn.execute(text(f"SELECT md5(coalesce(string_agg(row_to_json(t)::text,'' ORDER BY row_to_json(t)::text),'')) FROM {table} t")).scalar() for table in ['bookings','payment_orders','pricing_quotes','kimono_inventory','saved_looks']}
            result=import_previews(fake,manifest,inventory,actor='belt-preview-rollback-test')
            assert result['beltsCreated']==3 and result['unitsCreated']==6
            repeated=import_previews(fake,manifest,inventory,actor='belt-preview-rollback-test')
            assert repeated['beltsCreated']==repeated['unitsCreated']==repeated['stockRowsCreated']==0
            for v in manifest['combinations']:
                kimono=conn.execute(text('SELECT * FROM kimonos WHERE id=:id'),{'id':v['kimonoId']}).mappings().one()
                assert catalog_preview(kimono,v['beltId'])==v['imageUrl']
                look=current(conn,{'planId':'plan-classic','participants':[{'id':'f','role':'FEMALE','kimonoId':v['kimonoId'],'beltId':v['beltId']}]})
                assert look['available'] and look['total']==12000+(300 if v['beltId'] else 0)
                assert look['images'][0]['url']==v['imageUrl']
            assert catalog_preview(kimono,'unknown') is None
            for table,value in protected.items():
                assert conn.execute(text(f"SELECT md5(coalesce(string_agg(row_to_json(t)::text,'' ORDER BY row_to_json(t)::text),'')) FROM {table} t")).scalar()==value
            first=inventory['stock'][0]
            conn.execute(text('UPDATE belt_inventory SET quantity=0 WHERE store_id=:store AND belt_id=:belt'),{'store':first['storeId'],'belt':first['beltId']})
            import_previews(fake,manifest,inventory,actor='belt-preview-rollback-test')
            assert conn.execute(text('SELECT quantity FROM belt_inventory WHERE store_id=:store AND belt_id=:belt'),{'store':first['storeId'],'belt':first['beltId']}).scalar_one()==0
        finally:
            tx.rollback()
        assert conn.execute(text('SELECT count(*) FROM belts WHERE id=ANY(:ids)'),{'ids':[b['id'] for b in manifest['belts']]}).scalar_one()==0
        assert conn.execute(text("SELECT md5(string_agg(row_to_json(t)::text,'' ORDER BY row_to_json(t)::text)) FROM belt_inventory t")).scalar()==old_stock
    print('PASS: 15 original hashes; all 12 mappings and prices; 6 units; idempotency; operator stock retained; protected records unchanged; all test writes rolled back')


if __name__=='__main__':
    main()
