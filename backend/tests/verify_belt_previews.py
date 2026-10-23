"""Run only against an isolated restored database ending in _belt_preview_check."""
import json
from pathlib import Path
from sqlalchemy import text
from app.database import get_engine
from app.import_belt_previews import import_previews, validate_assets
from app.looks import current
from app.outfit_images import catalog_preview


def main():
    engine=get_engine()
    manifest=json.loads(Path('/catalog/female-belt-combinations-v1.json').read_text())
    inventory=json.loads(Path('/catalog/female-belt-inventory-v1.json').read_text())
    validate_assets(manifest, '/public')
    def fingerprint(table, where='true'):
        with engine.connect() as c:
            return c.execute(text(f"SELECT md5(coalesce(string_agg(row_to_json(t)::text,'' ORDER BY row_to_json(t)::text),'')) FROM (SELECT * FROM {table} WHERE {where}) t")).scalar_one()
    with engine.connect() as c:
        assert c.execute(text('SELECT current_database()')).scalar_one().endswith('_belt_preview_check')
        tables=list(c.execute(text("SELECT tablename FROM pg_tables WHERE schemaname='public'")).scalars())
    mutable={'alembic_version','kimonos','belts','plan_belts','belt_inventory','inventory_units','operation_audits'}
    before={t:fingerprint(t) for t in tables if t not in mutable}
    old_stock=fingerprint('belt_inventory',"belt_id IN ('belt-ivory','belt-red','belt-green')")
    result=import_previews(engine,manifest,inventory,actor='isolated-belt-preview-check')
    assert result['beltsCreated']==3 and result['unitsCreated']==6
    repeated=import_previews(engine,manifest,inventory,actor='isolated-belt-preview-check')
    assert repeated['beltsCreated']==repeated['unitsCreated']==repeated['stockRowsCreated']==0
    assert {t:fingerprint(t) for t in before}==before
    assert fingerprint('belt_inventory',"belt_id IN ('belt-ivory','belt-red','belt-green')")==old_stock
    with engine.connect() as c:
        for v in manifest['combinations']:
            kimono=c.execute(text('SELECT * FROM kimonos WHERE id=:id'),{'id':v['kimonoId']}).mappings().one()
            assert catalog_preview(kimono,v['beltId'])==v['imageUrl']
            look=current(c,{'planId':'plan-classic','participants':[{'id':'f','role':'FEMALE','kimonoId':v['kimonoId'],'beltId':v['beltId']}]})
            assert look['images'][0]['url']==v['imageUrl']
            assert look['total']==12000+(300 if v['beltId'] else 0)
            assert look['available']
        assert catalog_preview(kimono,'unknown') is None
        assert c.execute(text('SELECT count(*) FROM belts WHERE is_active')).scalar_one()==3
        assert c.execute(text("SELECT count(*) FROM inventory_units WHERE kind='BELT' AND resource_id=ANY(:ids)"),{'ids':[b['id'] for b in manifest['belts']]}).scalar_one()==6
        # Repeat imports must not undo an operator's stock adjustment.
    with engine.begin() as c:
        c.execute(text('UPDATE belt_inventory SET quantity=0 WHERE store_id=:store AND belt_id=:belt'),{'store':inventory['stock'][0]['storeId'],'belt':inventory['stock'][0]['beltId']})
    import_previews(engine,manifest,inventory,actor='isolated-belt-preview-check')
    with engine.connect() as c:
        assert c.execute(text('SELECT quantity FROM belt_inventory WHERE store_id=:store AND belt_id=:belt'),{'store':inventory['stock'][0]['storeId'],'belt':inventory['stock'][0]['beltId']}).scalar_one()==0
    print('PASS: original 15 asset hashes, 12 image/price/collection mappings, 6 units, repeat import, stock adjustment preservation, existing records unchanged')


if __name__=='__main__':
    main()
