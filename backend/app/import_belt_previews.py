"""Atomic, repeatable publication of approved images and explicitly confirmed stock."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from sqlalchemy import text
from app.database import get_engine


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate_assets(manifest, public_root):
    root = Path(public_root).resolve()
    for item in manifest['belts'] + manifest['combinations']:
        url = item['imageUrl']
        require(url.startswith('/assets/female-belt-combinations-v1/'), 'Unexpected asset location')
        file = (root / url.lstrip('/')).resolve()
        require(file.is_relative_to(root) and file.is_file(), 'Missing public image: ' + url)
        require(hashlib.sha256(file.read_bytes()).hexdigest() == item['sha256'], 'Image hash mismatch: ' + url)


def import_previews(engine, manifest, inventory, *, actor):
    require(manifest.get('userApproved') is True, 'Image approval required')
    belts, variants = manifest['belts'], manifest['combinations']
    bids = {b['id'] for b in belts}
    kids = {v['kimonoId'] for v in variants}
    require(len(belts) == len(bids) == 3 and len(kids) == 3, 'Three belts and three female kimonos required')
    require(len(variants) == 12 and {(v['kimonoId'], v['beltId']) for v in variants} == {(k, b) for k in kids for b in bids | {None}}, 'Complete, unique 3x4 matrix required')
    require(all(b['priceTwd'] == 300 for b in belts), 'Preserve approved belt price')
    require(inventory.get('userConfirmed') is True and inventory['mode'] == 'INDEPENDENT_NEW_STOCK', 'Explicit stock approval required')
    stock = inventory['stock']
    stores = {s['storeId'] for s in stock}
    require(len(stores) == 2 and len(stock) == 6 and {(s['storeId'], s['beltId']) for s in stock} == {(s, b) for s in stores for b in bids}, 'Six explicit stock rows required')
    require(all(type(s['quantity']) is int and s['quantity'] == 1 for s in stock), 'Approved stock is one per belt per store')
    require(actor and len(actor) <= 100, 'Actor required')
    require(not bids.intersection(manifest['archiveBeltIds']), 'New and archived IDs overlap')
    result = dict(beltsCreated=0, stockRowsCreated=0, unitsCreated=0, combinations=12, oldBeltsArchived=0)
    with engine.begin() as conn:
        conn.execute(text('LOCK TABLE kimonos,belts,plan_belts,belt_inventory,inventory_units IN EXCLUSIVE MODE'))
        found = conn.execute(text('SELECT id,gender FROM kimonos WHERE id=ANY(:ids)'), {'ids': sorted(kids)}).mappings().all()
        require(len(found) == 3 and all(r['gender'] == 'FEMALE' for r in found), 'Unknown female kimono IDs')
        require(set(conn.execute(text('SELECT id FROM stores WHERE is_active AND id=ANY(:ids)'), {'ids': sorted(stores)}).scalars()) == stores, 'Unknown or inactive stores')
        plans = set(manifest['planIds'])
        require(set(conn.execute(text('SELECT id FROM plans WHERE is_active AND id=ANY(:ids)'), {'ids': sorted(plans)}).scalars()) == plans, 'Unknown or inactive plans')
        for belt in belts:
            values = dict(id=belt['id'], name=belt['name'], color=belt['color'], price=belt['priceTwd'], image=belt['imageUrl'])
            old = conn.execute(text('SELECT id,name,color,price_twd FROM belts WHERE id=:id'), values).mappings().first()
            if old:
                require(old['name'] == values['name'] and old['color'] == values['color'] and old['price_twd'] == values['price'], 'Existing new belt was changed; refusing overwrite')
            else:
                conn.execute(text('INSERT INTO belts(id,name,color,price_twd,image_url,is_active) VALUES (:id,:name,:color,:price,:image,true)'), values)
                result['beltsCreated'] += 1
            conn.execute(text('UPDATE belts SET image_url=:image WHERE id=:id'), values)
            for plan in sorted(plans):
                conn.execute(text('INSERT INTO plan_belts(plan_id,belt_id,is_included) VALUES (:plan,:belt,false) ON CONFLICT DO NOTHING'), dict(plan=plan, belt=belt['id']))
        for kid in sorted(kids):
            matrix = [{key: v[key] for key in ('beltId', 'beltName', 'imageUrl', 'sha256')} for v in variants if v['kimonoId'] == kid]
            default = next(v['imageUrl'] for v in matrix if v['beltId'] is None)
            conn.execute(text('UPDATE kimonos SET outfit_previews=CAST(:matrix AS jsonb),outfit_preview_url=:image WHERE id=:id'), dict(id=kid, matrix=json.dumps(matrix), image=default))
        for row in stock:
            values = dict(store=row['storeId'], belt=row['beltId'], quantity=row['quantity'])
            # Once published, operator adjustments are authoritative. Re-import cannot replenish stock.
            exists = conn.execute(text('SELECT 1 FROM belt_inventory WHERE store_id=:store AND belt_id=:belt'), values).first()
            if exists:
                continue
            conn.execute(text('INSERT INTO belt_inventory(store_id,belt_id,quantity) VALUES (:store,:belt,:quantity)'), values)
            result['stockRowsCreated'] += 1
            conn.execute(text("INSERT INTO inventory_units(id,store_id,kind,resource_id) VALUES (:unit,:store,'BELT',:belt)"), {**values, 'unit': f"BELT-{row['storeId']}-{row['beltId']}-001"})
            result['unitsCreated'] += 1
        result['oldBeltsArchived'] = conn.execute(text('UPDATE belts SET is_active=false WHERE id=ANY(:ids) AND is_active'), {'ids': manifest['archiveBeltIds']}).rowcount
        from app.lifecycle import audit
        audit(conn, actor, None, 'BELT_PREVIEW_IMPORT', manifest['assetVersion'], datetime.now(timezone.utc), result=result)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--inventory', type=Path, required=True)
    parser.add_argument('--public-root', type=Path, required=True)
    parser.add_argument('--actor', required=True)
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text())
    validate_assets(manifest, args.public_root)
    print(json.dumps(import_previews(get_engine(), manifest, json.loads(args.inventory.read_text()), actor=args.actor), ensure_ascii=False))


if __name__ == '__main__':
    main()
