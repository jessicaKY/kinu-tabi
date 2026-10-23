"""Explicit, atomic import of approved outfit catalog and independent stock.

Inventory counts must be supplied in a separate reviewed config. Never copies
old SKU IDs, rewrites order snapshots, or transfers previously allocated units.
"""
import argparse
import json
from pathlib import Path

from sqlalchemy import text

from app.database import get_engine


def require(condition, message='Invalid catalog import config'):
    if not condition:
        raise ValueError(message)


def import_catalog(engine, manifest, inventory, *, actor):
    items = manifest['items']
    require(len(items) == 6 and all(item['userApproved'] for item in items), 'Six approved images required')
    ids = {item['proposedNewKimonoId'] for item in items}
    require(len(ids) == 6 and {item['role'] for item in items} == {'FEMALE', 'MALE'})
    require(inventory['mode'] == 'INDEPENDENT_NEW_STOCK', 'No implicit stock reassignment')
    require(inventory.get('userConfirmed') is True, 'Confirm counts before importing stock')
    require(actor and len(actor) <= 100)
    rows = inventory['stock']
    require(rows and len({(r['storeId'], r['kimonoId']) for r in rows}) == len(rows))
    require({r['kimonoId'] for r in rows} == ids, 'Every new SKU needs an explicit stock entry')
    require(all(r['kimonoId'] in ids and type(r['quantity']) is int and 0 <= r['quantity'] <= 100 for r in rows))
    old_ids = inventory.get('deactivateKimonoIds', [])
    require(not ids.intersection(old_ids), 'New SKUs cannot be archived as old ones')
    result = {'productsCreated': 0, 'stockRowsCreated': 0, 'unitsCreated': 0, 'oldProductsArchived': 0}
    with engine.begin() as conn:
        # Quoting holds SHARE locks on this set; publication must be atomic.
        conn.execute(text('LOCK TABLE kimonos,kimono_inventory,inventory_units IN EXCLUSIVE MODE'))
        require(conn.execute(text("SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='kimonos' AND column_name='outfit_preview_url'")).first(), 'Apply 0012 first')
        stores = set(conn.execute(text('SELECT id FROM stores WHERE is_active')).scalars())
        require(all(r['storeId'] in stores for r in rows), 'Unknown or inactive store')
        for item in items:
            values = {'id': item['proposedNewKimonoId'], 'name': item['proposedDisplayName'],
                      'gender': item['role'], 'color': item['proposedColor'],
                      'preview': '/assets/outfit-previews-v1/' + item['outfitPreviewPath']}
            old = conn.execute(text('SELECT * FROM kimonos WHERE id=:id'), values).mappings().first()
            if old:
                require(all(old[key] == values[key] for key in ('name', 'gender', 'color')), 'Existing new SKU was edited; import will not overwrite it')
                require(old['outfit_preview_url'] == values['preview'], 'Preview reference conflict')
            else:
                conn.execute(text('INSERT INTO kimonos(id,name,gender,color,image_url,outfit_preview_url,is_active) VALUES (:id,:name,:gender,:color,NULL,:preview,true)'), values)
                result['productsCreated'] += 1
        for row in rows:
            values = {'store': row['storeId'], 'id': row['kimonoId'], 'quantity': row['quantity']}
            old = conn.execute(text('SELECT quantity FROM kimono_inventory WHERE store_id=:store AND kimono_id=:id'), values).first()
            if old:
                # Operator stock adjustments after publication are authoritative.
                continue
            conn.execute(text('INSERT INTO kimono_inventory(store_id,kimono_id,quantity) VALUES (:store,:id,:quantity)'), values)
            result['stockRowsCreated'] += 1
            for n in range(row['quantity']):
                conn.execute(text("INSERT INTO inventory_units(id,store_id,kind,resource_id) VALUES (:unit,:store,'KIMONO',:id)"),
                             {**values, 'unit': f"KIMONO-{row['storeId']}-{row['kimonoId']}-{n+1:03}"})
                result['unitsCreated'] += 1
        if old_ids:
            existing = set(conn.execute(text('SELECT id FROM kimonos WHERE id=ANY(:ids)'), {'ids': old_ids}).scalars())
            require(existing == set(old_ids), 'Unknown old SKU in archive list')
            result['oldProductsArchived'] = conn.execute(text('UPDATE kimonos SET is_active=false WHERE id=ANY(:ids) AND is_active'), {'ids': old_ids}).rowcount
        from app.lifecycle import audit
        from datetime import datetime, timezone
        audit(conn, actor, None, 'OUTFIT_CATALOG_IMPORT', 'outfit-previews-v1', datetime.now(timezone.utc), result=result)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--inventory', type=Path, required=True)
    parser.add_argument('--actor', required=True)
    args = parser.parse_args()
    print(json.dumps(import_catalog(get_engine(), json.loads(args.manifest.read_text()),
                                   json.loads(args.inventory.read_text()), actor=args.actor), ensure_ascii=False))


if __name__ == '__main__':
    main()
