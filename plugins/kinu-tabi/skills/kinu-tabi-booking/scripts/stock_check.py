"""Read live public stock and slots; no member identity, holds or writes."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
import json
import re
import sys
import urllib.request
from urllib.parse import urlencode
from public_catalog import ORIGIN, read_catalog, display_choice


def get_rows(path):
    url = ORIGIN + path
    with urllib.request.urlopen(urllib.request.Request(url, headers={'Accept': 'application/json'}), timeout=15) as response:
        if response.url != url:
            raise ValueError('Unexpected redirect')
        value = json.load(response)
    rows = value.get('data') if isinstance(value, dict) else value
    if not isinstance(rows, list):
        raise ValueError('Invalid response')
    return rows


def match(items, value):
    found = [x for x in items if x['id'] == value or x['name'] == value]
    return found[0] if len(found) == 1 else None


def evaluate(garments, belts, plans, rows, slots, selection=None):
    quantities = {}
    for row in rows:
        key = (row.get('kind'), row.get('resourceId', row.get('resource_id')))
        n = row.get('remainingQuantity', row.get('remaining_quantity'))
        if type(n) is not int or n < 0:
            raise ValueError('Invalid inventory quantity')
        quantities[key] = n
    plan = match(plans, selection.get('planId')) if selection else None
    people = selection.get('participants', []) if selection else []
    selected = []
    problems = []
    usage = Counter()
    if selection and not plan:
        problems.append('所選方案不適用此門市。')
    if plan and (len(people) < (2 if plan.get('kind') == 'COUPLE' else 1) or len(people) > plan.get('maxParticipants', 3)):
        problems.append('人數不符合所選方案。')
    for person in people:
        garment = match(garments, person.get('kimonoId'))
        belt = match(belts, person.get('beltId')) if person.get('beltId') else None
        if not garment or garment.get('gender') != person.get('role'):
            problems.append('所選和服無法辨識，請選擇圖片中的實際款式。')
        else:
            usage['KIMONO', garment['id']] += 1
            if quantities.get(('KIMONO', garment['id']), 0) < usage['KIMONO', garment['id']]:
                problems.append(garment['name'] + '當日數量不足。')
        if person.get('beltId'):
            allowed = set((plan or {}).get('includedBeltIds', []) + (plan or {}).get('optionalBeltIds', []))
            compatible = garment and belt and any(v.get('beltId') == belt['id'] for v in garment.get('outfitPreviews', []))
            if person.get('role') != 'FEMALE' or not belt or belt['id'] not in allowed or not compatible:
                problems.append('所選腰帶不適用此搭配。')
            else:
                usage['BELT', belt['id']] += 1
                if quantities.get(('BELT', belt['id']), 0) < usage['BELT', belt['id']]:
                    problems.append(belt['name'] + '當日數量不足。')
        selected.append((garment, belt))
    live_slots = [s for s in slots if s.get('available', True) and s.get('capacitySufficient', True) and s.get('bookingEnabled', True)]
    if selection:
        matches = [s for s in live_slots if selection.get('slot') in (s['id'], s.get('label'), s.get('startTime'))]
        if len(matches) != 1:
            problems.append('所選場次目前無法容納全員，請選擇其他時段。')
    candidates = []
    for i, person in enumerate(people or [{'role': 'FEMALE'}, {'role': 'MALE'}]):
        own_garment, own_belt = selected[i] if people else (None, None)
        choices = []
        for garment in garments:
            n = usage['KIMONO', garment['id']] - int(bool(own_garment and own_garment['id'] == garment['id']))
            if garment.get('gender') != person.get('role') or quantities.get(('KIMONO', garment['id']), 0) <= n:
                continue
            choice = display_choice(garment, len(choices) + 1)
            choice.update(kimonoId=garment['id'], remainingQuantity=quantities['KIMONO', garment['id']], beltOptions=[])
            if person.get('role') == 'FEMALE':
                allowed = set((plan or {}).get('includedBeltIds', []) + (plan or {}).get('optionalBeltIds', []))
                for variant in garment.get('outfitPreviews', []):
                    belt_id = variant.get('beltId')
                    count = usage['BELT', belt_id] - int(bool(own_belt and own_belt['id'] == belt_id))
                    if belt_id is None or (belt_id in allowed and quantities.get(('BELT', belt_id), 0) > count):
                        preview = display_choice({'name':variant.get('beltName') or '基本腰帶', 'imageUrl':variant.get('imageUrl')}, 1)
                        choice['beltOptions'].append({'beltId':belt_id, 'name':preview['name'], 'imageUrl':preview['imageUrl']})
            choices.append(choice)
        candidates.append({'participant': i + 1, 'role':person.get('role'), 'choices':choices})
    return {'status':'checked', 'selectionAvailable':not problems if selection else None,
            'problems':list(dict.fromkeys(problems)), 'alternatives':candidates, 'slots':live_slots,
            'holdsInventory':False}


def check_stock(store_id, day, party_size, selection=None):
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', store_id) or not 1 <= party_size <= 3:
        return {'status':'unknown', 'selectionAvailable':False, 'holdsInventory':False, 'message':'門市或人數尚無法核實，請保留資料到網站對應步驟確認。'}
    date.fromisoformat(day)
    try:
        with ThreadPoolExecutor(max_workers=6) as pool:
            catalogs = {k:pool.submit(read_catalog, k) for k in ('stores','plans','kimonos','belts')}
            inventory = pool.submit(get_rows, '/api/stores/' + store_id + '/inventory?' + urlencode({'date':day}))
            times = pool.submit(get_rows, '/api/stores/' + store_id + '/availability?' + urlencode({'from':day,'to':day,'partySize':party_size}))
            data = {k:f.result() for k,f in catalogs.items()}
            rows, slots = inventory.result(), times.result()
        if not all(x['ok'] for x in data.values()):
            raise ValueError('Catalog not available')
        store = match(data['stores']['items'], store_id)
        if not store:
            raise ValueError('Unknown store')
        plans = [p for p in data['plans']['items'] if (not p.get('storeIds') or store_id in p['storeIds']) and (not p.get('cities') or store['city'] in p['cities'])]
        result = evaluate(data['kimonos']['items'], data['belts']['items'], plans, rows, slots, selection)
        return {**result, 'storeId':store_id, 'date':day, 'checkedAtUTC':datetime.now(timezone.utc).isoformat()}
    except (OSError, ValueError, KeyError, TypeError):
        return {'status':'unknown', 'selectionAvailable':False, 'holdsInventory':False,
                'message':'當日庫存暫時無法確認，保留資料並在網站第三步核對，不可稱可租。'}


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--store-id', required=True)
    parser.add_argument('--date', required=True)
    parser.add_argument('--party-size',type=int,default=1)
    parser.add_argument('--selection',action='store_true',help='Read confirmed selection JSON from stdin; never transmitted')
    args=parser.parse_args()
    selection=json.load(sys.stdin) if args.selection else None
    result=check_stock(args.store_id,args.date,args.party_size,selection)
    print(json.dumps(result,ensure_ascii=False))
    raise SystemExit(0 if result['status']=='checked' and result.get('selectionAvailable') is not False else 2)
