"""Insert missing demo records atomically; never reset existing records."""
import argparse
import json
import re
import sys
from datetime import date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import MetaData, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError

from app.database import get_engine

FILES = ('stores', 'kimonos', 'belts', 'photography-options', 'plans', 'inventory', 'slots')
TABLE_ORDER = (
    'stores', 'kimonos', 'belts', 'photography_options', 'plans', 'plan_stores',
    'photography_option_stores', 'plan_belts', 'plan_photography_options',
    'kimono_inventory', 'belt_inventory', 'slots',
)
RELATION_FIELDS = {
    'plans': {'storeIds', 'includedBeltIds', 'optionalBeltIds',
              'includedPhotographyOptionIds', 'optionalPhotographyOptionIds'},
    'photography-options': {'storeIds'},
}


def load_seeds(directory):
    result = {}
    for name in FILES:
        path = directory / (name + '.json')
        records = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(records, list) or not records or not all(isinstance(r, dict) for r in records):
            raise ValueError(f'{path.name} 必須是非空的物件陣列')
        result[name] = records
    return result


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate(data):
    ids = {}
    for name in FILES:
        rows = data[name]
        if name == 'inventory':
            keys = [(r['storeId'], r['itemType'], r['itemId']) for r in rows]
        else:
            keys = [r['id'] for r in rows]
            require(all(isinstance(k, str) and k.strip() for k in keys), f'{name}: ID 不可空白')
            ids[name] = set(keys)
        require(len(set(keys)) == len(keys), f'{name}: 重複 ID 或商品庫存關聯')
    for name in ('plans', 'photography-options'):
        for row in data[name]:
            require(bool(row['storeIds']), f'{name}: 至少指定一間門市')
            require(set(row['storeIds']) <= ids['stores'], f'{name}: 無效門市關聯')
    for plan in data['plans']:
        for included, optional, target in (
            ('includedBeltIds', 'optionalBeltIds', 'belts'),
            ('includedPhotographyOptionIds', 'optionalPhotographyOptionIds', 'photography-options'),
        ):
            require(set(plan[included] + plan[optional]) <= ids[target], f'plans: 無效 {target} 關聯')
            require(not set(plan[included]) & set(plan[optional]), f'plans: 內含與選配的 {target} 不可重複')
        require(plan['currency'] == 'TWD' and plan['taxIncluded'] is True, 'plans: 需為含稅台幣')
    for row in data['inventory']:
        require(row['itemType'] in ('kimono', 'belt'), 'inventory: 無效 itemType')
        target = 'kimonos' if row['itemType'] == 'kimono' else 'belts'
        require(row['itemId'] in ids[target] and row['storeId'] in ids['stores'], 'inventory: 無效商品／門市關聯')
        require(type(row['quantity']) is int and row['quantity'] >= 0, 'inventory: 件數必須為非負整數')
    stores = {r['id']: r for r in data['stores']}
    slot_keys = set()
    for row in data['slots']:
        require(row['storeId'] in stores, 'slots: 無效門市關聯')
        day = date.fromisoformat(row['date'])
        clock = time.fromisoformat(row['startTime'])
        store = stores[row['storeId']]
        require(clock.minute in (0, 30) and clock.second == 0 and clock.microsecond == 0, 'slots: 須為整點或半點')
        require(time.fromisoformat(store['openingTime']) <= clock <= time.fromisoformat(store['lastDressingTime']), 'slots: 超出門市受理時間')
        require(type(row['capacity']) is int and row['capacity'] >= 0, 'slots: 容量必須為非負整數')
        # weeklyClosedDays follows Python weekday: Monday=0, Sunday=6.
        require(day.weekday() not in store['weeklyClosedDays'] and row['date'] not in store['specialClosures'], 'slots: 休業日不可排入時段')
        key = (row['storeId'], day, clock)
        require(key not in slot_keys, 'slots: 同門市日期時段重複')
        slot_keys.add(key)


def snake(name):
    return re.sub(r'(?<!^)(?=[A-Z])', '_', name).lower()


def normalize(row, excluded=()):
    result = {snake(k): v for k, v in row.items() if k not in excluded}
    for name in ('opening_time', 'closing_time', 'last_dressing_time', 'return_deadline', 'start_time'):
        if name in result:
            result[name] = time.fromisoformat(result[name])
    if 'date' in result:
        result['date'] = date.fromisoformat(result['date'])
    if 'special_closures' in result:
        result['special_closures'] = [date.fromisoformat(v) for v in result['special_closures']]
    return result


def prepare_records(data, today):
    validate(data)
    records = {name: [] for name in TABLE_ORDER}
    for source, target in (
        ('stores', 'stores'), ('kimonos', 'kimonos'), ('belts', 'belts'),
        ('photography-options', 'photography_options'), ('plans', 'plans'),
    ):
        records[target] = [normalize(r, RELATION_FIELDS.get(source, ())) for r in data[source]]
    for row in data['plans']:
        records['plan_stores'].extend({'plan_id': row['id'], 'store_id': s} for s in row['storeIds'])
        for field, table, key, included in (
            ('includedBeltIds', 'plan_belts', 'belt_id', True),
            ('optionalBeltIds', 'plan_belts', 'belt_id', False),
            ('includedPhotographyOptionIds', 'plan_photography_options', 'photography_option_id', True),
            ('optionalPhotographyOptionIds', 'plan_photography_options', 'photography_option_id', False),
        ):
            records[table].extend({'plan_id': row['id'], key: item, 'is_included': included} for item in row[field])
    for row in data['photography-options']:
        records['photography_option_stores'].extend({'photography_option_id': row['id'], 'store_id': s} for s in row['storeIds'])
    for row in data['inventory']:
        kind = row['itemType']
        records[kind + '_inventory'].append({'store_id': row['storeId'], kind + '_id': row['itemId'], 'quantity': row['quantity']})
    records['slots'] = [normalize(r) for r in data['slots'] if date.fromisoformat(r['date']) >= today]
    require(bool(records['slots']), '時段 JSON 全部過期，請先準備有效日期，未匯入任何資料')
    return records, len(data['slots']) - len(records['slots'])


def import_seeds(engine, data, today=None):
    today = today or datetime.now(ZoneInfo('Asia/Tokyo')).date()
    records, expired = prepare_records(data, today)
    summary = {}
    with engine.begin() as conn:
        # Serialize seed runs, without implementing reservation resource locks here.
        conn.execute(text('SELECT pg_advisory_xact_lock(731319002)'))
        revision = conn.execute(text('SELECT version_num FROM alembic_version')).scalar_one()
        require(revision in ('0004_twd_catalog','0005_authorization_state','0006_booking_services','0007_inventory_operations','0008_member_profiles','0009_capture_projection','0010_captured_amount','0011_try_on','0012_catalog_previews','0013_saved_looks','0014_mcp_try_on','0015_payment_environment','0016_website_quota','0017_merge_catalog_quota','0018_selected_outfit_reference','0019_image_edits'), '資料庫 migration 版本與匯入工具不符')
        metadata = MetaData()
        metadata.reflect(bind=conn, only=TABLE_ORDER)
        for name in TABLE_ORDER:
            table = metadata.tables[name]
            rows = records[name]
            unknown = set().union(*(set(r) for r in rows)) - set(table.c.keys()) if rows else set()
            require(not unknown, f'{name}: 不支援欄位 {sorted(unknown)}')
            if not rows:
                summary[name] = {'inserted': 0, 'preserved': 0}
                continue
            # Collapse identical repeated relationship entries; conflicting values fail.
            unique = {}
            for row in rows:
                key = tuple(row[c.name] for c in table.primary_key)
                require(key not in unique or unique[key] == row, f'{name}: 關聯資料互相矛盾')
                unique[key] = row
            rows = list(unique.values())
            statement = insert(table).values(rows).on_conflict_do_nothing(
                index_elements=list(table.primary_key.columns)
            ).returning(*table.primary_key.columns)
            inserted = len(conn.execute(statement).all())
            summary[name] = {'inserted': inserted, 'preserved': len(rows) - inserted}
        if revision in ('0007_inventory_operations','0008_member_profiles','0009_capture_projection','0010_captured_amount','0011_try_on','0012_catalog_previews','0013_saved_looks','0014_mcp_try_on','0015_payment_environment','0016_website_quota','0017_merge_catalog_quota','0018_selected_outfit_reference','0019_image_edits'):
            from app.operations import sync_units
            sync_units(conn)
            conn.execute(text("UPDATE plans SET photography_refund_amount=3000 WHERE id='plan-outdoor' AND photography_refund_amount=0"))
    return {'tables': summary, 'expiredSlotsSkipped': expired, 'japanDate': today.isoformat()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, default=Path('/app/data/seeds'))
    args = parser.parse_args()
    try:
        result = import_seeds(get_engine(), load_seeds(args.directory))
    except (OSError, ValueError, KeyError, TypeError, SQLAlchemyError) as error:
        # Do not print database URLs, parameters, or credentials from driver exceptions.
        if isinstance(error, SQLAlchemyError):
            detail = '資料庫限制或連線檢查失敗；本次交易未提交，請檢查 migration 與資料關聯。'
        else:
            detail = str(error)
        print('匯入失敗：' + detail, file=sys.stderr)
        raise SystemExit(1)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
