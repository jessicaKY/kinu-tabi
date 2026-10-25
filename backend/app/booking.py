"""Step 5: immutable server quotes and atomic holds. No orders or payments."""
from collections import Counter
from datetime import date, datetime, timedelta
import hashlib
import json
import secrets
from typing import Annotated, Literal

from fastapi import Depends, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, model_validator
from sqlalchemy import select, text

from app.identity import member

ACTIVE = "(h.status IN ('PAYMENT_PENDING','CONFIRMED') OR (h.status='HELD' AND h.expires_at>:now))"


def fail(message, status=409):
    raise HTTPException(status, message)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def lock(conn, key, allow_deleted=False):
    # Stable signed bigint; namespace prevents accidental cross-feature collision.
    number = int.from_bytes(hashlib.sha256(('kinu-step5:' + key).encode()).digest()[:8], 'big', signed=True)
    conn.execute(text('SELECT pg_advisory_xact_lock(:key)'), {'key': number})
    if key.startswith('owner:') and not allow_deleted and conn.execute(text('SELECT 1 FROM account_deletions WHERE uid=:uid'),{'uid':key[6:]}).first():
        fail('帳號已申請永久刪除，不能再執行此操作。',403)


def instant(request):
    return request.app.state.clock()


def write_connection(request: Request):
    with request.app.state.engine.begin() as conn:
        conn.execute(text("SET LOCAL lock_timeout='5s'"))
        if request.method == 'GET':
            conn.execute(text('SET TRANSACTION READ ONLY'))
        yield conn


class Model(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


Id = Annotated[str, Field(min_length=1, max_length=128)]


class Person(Model):
    participantId: Id
    role: Literal['FEMALE', 'MALE']
    kimonoId: Id
    beltId: Id | None = None


class DraftInput(Model):
    planId: Id
    city: Literal['tokyo', 'kyoto']
    storeId: Id
    date: Annotated[str, Field(pattern=r'^\d{4}-\d{2}-\d{2}$')]
    slot: Id
    participants: Annotated[list[Person], Field(min_length=1, max_length=3)]
    photography: StrictBool = False
    name: Annotated[str, Field(min_length=1, max_length=100)]
    email: Annotated[str, Field(min_length=3, max_length=254)]
    phone: Annotated[str, Field(min_length=3, max_length=40)]
    acceptedPolicy: StrictBool
    version: StrictInt | None = None
    draftId: Id | None = None

    @model_validator(mode='after')
    def validate_content(self):
        try:
            date.fromisoformat(self.date)
        except ValueError:
            raise ValueError('日期無效') from None
        if not self.name.strip() or '@' not in self.email or not self.phone.strip():
            raise ValueError('請填寫聯絡資料')
        if len({p.participantId for p in self.participants}) != len(self.participants):
            raise ValueError('旅客識別不可重複')
        if any(p.role == 'MALE' and p.beltId for p in self.participants):
            raise ValueError('男生無可選配件')
        return self


class QuoteInput(Model):
    draftId: Id
    version: Annotated[int, Field(strict=True, ge=1)]


class HoldInput(Model):
    draftId: Id
    quoteToken: Id


def payload(body):
    return body.model_dump(exclude={'version', 'draftId'})


def owned(conn, table, identifier, uid, locked=False):
    # Fixed internal table names only.
    column = 'order_no' if table == 'payment_orders' else 'id'
    query = f'SELECT * FROM {table} WHERE {column}=:id AND owner_uid=:uid' + (' FOR UPDATE' if locked else '')
    row = conn.execute(text(query), {'id': identifier, 'uid': uid}).mappings().first()
    if not row:
        fail('查無本人資料。', 404)
    return row


def key_value(key):
    if not key or not 8 <= len(key) <= 128:
        fail('請提供有效的 Idempotency-Key。', 422)
    return key


def catalog_snapshot(conn, request, draft):
    from app.main import active_row, JAPAN, plan_data
    t = request.app.state.metadata.tables
    # Keep price/eligibility edits from racing between validation and commit.
    conn.execute(text('LOCK TABLE stores,plans,kimonos,belts,photography_options,plan_stores,plan_belts,plan_photography_options,photography_option_stores,slots,kimono_inventory,belt_inventory,inventory_units IN SHARE MODE'))
    store = active_row(conn, t['stores'], draft['storeId'])
    plan = plan_data(conn, t, active_row(conn, t['plans'], draft['planId']))
    people = draft['participants']
    if store['city'] != draft['city'] or store['id'] not in plan['store_ids']:
        fail('方案不適用此城市或門市。', 422)
    if not plan['participant_count'] <= len(people) <= plan['max_participants']:
        fail('旅客人數不符合方案。', 422)
    if plan['kind'] == 'COUPLE' and [p['role'] for p in people[:2]] != ['FEMALE', 'MALE']:
        fail('情侶方案首兩位須為女生和服與男生和服。', 422)
    slot = conn.execute(select(t['slots']).where(t['slots'].c.id == draft['slot'])).mappings().first()
    day = date.fromisoformat(draft['date'])
    from app.booking_schedule import booking_window
    if day.isoformat() > booking_window(instant(request))['through']:
        fail('目前僅開放未來 12 個月內的預約，請重新選擇日期。', 422)
    if not slot or not slot['is_active'] or slot['store_id'] != store['id'] or slot['date'] != day:
        fail('門市、日期與場次不符，請重新選擇。', 422)
    starts = datetime.combine(day, slot['start_time'], tzinfo=JAPAN)
    if (starts <= instant(request) or day.weekday() in store['weekly_closed_days'] or
            day in store['special_closures'] or not store['opening_time'] <= slot['start_time'] <= store['last_dressing_time']):
        fail('此場次已開始、休業或不在受理時間內。')
    items = [{'label': plan['name'], 'amount': plan['price_twd']}]
    if len(people) > plan['participant_count']:
        items.append({'label': '加增旅客', 'amount': (len(people) - plan['participant_count']) * plan['additional_guest_price_twd']})
    resources = Counter()
    for person in people:
        kimono = active_row(conn, t['kimonos'], person['kimonoId'])
        if kimono['gender'] != person['role']:
            fail('和服與旅客角色不符。', 422)
        resources['KIMONO', kimono['id']] += 1
        if person.get('beltId'):
            if person['role'] != 'FEMALE':
                fail('男生無可選配件。', 422)
            belt = active_row(conn, t['belts'], person['beltId'])
            included = belt['id'] in plan['included_belt_ids']
            if not included and belt['id'] not in plan['optional_belt_ids']:
                fail('此腰帶不適用方案。', 422)
            resources['BELT', belt['id']] += 1
            items.append({'label': belt['name'] + ('（方案內含）' if included else ''), 'amount': 0 if included else belt['price_twd']})
    photos = list(plan['included_photography_option_ids'])
    if draft['photography'] and 'photo-outdoor' not in photos:
        if 'photo-outdoor' not in plan['optional_photography_option_ids']:
            fail('此方案不適用室外拍攝。', 422)
        photos.append('photo-outdoor')
    photography_refund_amount = 0
    for photo_id in photos:
        photo = active_row(conn, t['photography_options'], photo_id)
        allowed = conn.execute(select(t['photography_option_stores']).where(
            t['photography_option_stores'].c.photography_option_id == photo_id,
            t['photography_option_stores'].c.store_id == store['id'])).first()
        if not allowed or photo['booking_mode'] != 'ONLINE' or photo['price_twd'] is None or len(people) > photo['max_participants']:
            fail('攝影選項不可在線上預約；棚拍請洽實體門市。', 422)
        included = photo_id in plan['included_photography_option_ids']
        items.append({'label': photo['name'] + ('（方案內含）' if included else ''), 'amount': 0 if included else photo['price_twd']})
        if photo_id == 'photo-outdoor':
            photography_refund_amount = plan['photography_refund_amount'] if included else photo['price_twd']
    # All totals originate in the DB; snapshot includes choices, prices and line items.
    snapshot = {'draft': draft, 'lineItems': items, 'total': sum(i['amount'] for i in items),
                'resources': [{'kind': k, 'resourceId': r, 'quantity': q} for (k, r), q in sorted(resources.items())]}
    snapshot['photographyOptionIds'] = photos
    snapshot['photographyRefundAmount'] = photography_refund_amount
    return snapshot, starts


def has_outdoor_photography(snapshot):
    if 'photographyOptionIds' in snapshot:
        return 'photo-outdoor' in snapshot['photographyOptionIds']
    # Existing quotes retain their original snapshots, including valid zero prices.
    return snapshot['draft']['photography'] or snapshot['draft']['planId'] == 'plan-outdoor'


def usage(conn, store_id, day, now):
    args = {'store': store_id, 'day': day, 'now': now}
    resources = {(r['kind'], r['resource_id']): r['quantity'] for r in conn.execute(text(f'''
      SELECT i.kind,i.resource_id,sum(i.quantity) quantity FROM hold_items i JOIN resource_holds h ON h.id=i.hold_id
      WHERE h.store_id=:store AND h.date=:day AND {ACTIVE} GROUP BY i.kind,i.resource_id'''), args).mappings()}
    slots = dict(conn.execute(text(f'''SELECT h.slot_id,sum(h.party_size) FROM resource_holds h
      WHERE h.store_id=:store AND h.date=:day AND {ACTIVE} GROUP BY h.slot_id'''), args).all())
    return resources, slots


def check_resources(conn, request, snapshot):
    draft = snapshot['draft']
    day = date.fromisoformat(draft['date'])
    now = instant(request)
    used, slot_usage = usage(conn, draft['storeId'], day, now)
    t = request.app.state.metadata.tables
    for item in snapshot['resources']:
        inv = t['kimono_inventory' if item['kind'] == 'KIMONO' else 'belt_inventory']
        column = inv.c.kimono_id if item['kind'] == 'KIMONO' else inv.c.belt_id
        quantity = conn.execute(select(inv.c.quantity).where(inv.c.store_id == draft['storeId'], column == item['resourceId']).with_for_update(read=True)).scalar_one_or_none()
        from app.operations import usable_quantity
        quantity=usable_quantity(conn,item['kind'],item['resourceId'],draft['storeId'],day,quantity or 0)
        if quantity is None or quantity - used.get((item['kind'], item['resourceId']), 0) < item['quantity']:
            fail('所選和服或腰帶的當日庫存不足，請重新選擇。')
    slot = t['slots']
    capacity = conn.execute(select(slot.c.capacity).where(slot.c.id == draft['slot']).with_for_update(read=True)).scalar_one()
    if capacity - slot_usage.get(draft['slot'], 0) < len(draft['participants']):
        fail('此時段剩餘名額不足，請重新選擇時段。')
    if has_outdoor_photography(snapshot):
        from app.operations import photography_usage
        photo_capacity=conn.execute(text('SELECT photography_capacity FROM slots WHERE id=:id'),{'id':draft['slot']}).scalar_one()
        photo_used=photography_usage(conn,draft['storeId'],day,now)
        if photo_capacity-photo_used.get(draft['slot'],0)<len(draft['participants']): fail('此時段攝影名額不足，請重新選擇。')


def quote_result(row):
    return {'quoteToken': row['id'], 'currency': row.get('currency', 'JPY'), 'total': row['total'],
            'lineItems': row['line_items'], 'expiresAt': row['expires_at'].isoformat()}


def hold_result(conn, request, row):
    now = instant(request)
    status = 'EXPIRED' if row['status'] == 'HELD' and row['expires_at'] <= now else row['status']
    quote = conn.execute(text('SELECT * FROM pricing_quotes WHERE id=:id'), {'id': row['quote_id']}).mappings().one()
    draft = dict(quote['snapshot']['draft'])
    draft['participants'] = [{**{k: v for k, v in p.items() if k != 'participantId'}, 'id': p['participantId']} for p in draft['participants']]
    return {'draft': {**draft, 'draftId': row['draft_id'], 'version': quote['draft_version']}, 'holdId': row['id'], 'status': status, 'expiresAt': row['expires_at'].isoformat(),
            'serverTime': now.isoformat(), 'total': quote['total'], 'quote': quote_result(quote)}


def install(app):
    from app.main import response
    DB = Annotated[object, Depends(write_connection)]
    UID = Annotated[str, Depends(member)]
    # Only draft routes accept MCP identity; quote, holds and payments remain website-only.
    from app.mcp_identity import try_on_member
    DraftUID = Annotated[str, Depends(try_on_member)]

    @app.post('/api/mcp/booking-drafts', tags=['MCP本人草稿'])
    @app.post('/api/booking-drafts', tags=['草稿與報價'])
    def create_draft(body: DraftInput, request: Request, conn: DB, uid: DraftUID,
                     key: Annotated[str | None, Header(alias='Idempotency-Key')] = None):
        if request.url.path.startswith('/api/mcp/') and body.acceptedPolicy:
            fail('MCP 草稿不能代替網站確認取消政策。', 422)
        key = key_value(key)
        data, hashed = payload(body), digest(payload(body))
        lock(conn, 'owner:' + uid)
        old = conn.execute(text('SELECT * FROM booking_drafts WHERE owner_uid=:uid AND create_key=:key'), {'uid': uid, 'key': key}).mappings().first()
        if old:
            if old['create_hash'] != hashed:
                fail('相同請求識別不能用於不同內容。')
            return response({'draftId': old['id'], 'version': old['version']})
        catalog_snapshot(conn, request, data)
        identifier = secrets.token_urlsafe(24)
        conn.execute(text('''INSERT INTO booking_drafts VALUES (:id,:uid,1,CAST(:data AS jsonb),:key,:hash,:now,:now)'''),
                     {'id': identifier, 'uid': uid, 'data': json.dumps(data), 'key': key, 'hash': hashed, 'now': instant(request)})
        return response({'draftId': identifier, 'version': 1})

    @app.get('/api/mcp/booking-drafts/{draft_id}', tags=['MCP本人草稿'])
    @app.get('/api/booking-drafts/{draft_id}', tags=['草稿與報價'])
    def get_draft(draft_id: str, request: Request, conn: DB, uid: DraftUID):
        row = owned(conn, 'booking_drafts', draft_id, uid)
        data = dict(row['payload'])
        data['participants'] = [{**{k: v for k, v in p.items() if k != 'participantId'}, 'id': p['participantId']} for p in data['participants']]
        return response({**data, 'draftId': row['id'], 'version': row['version'], 'acceptedPolicy': False})

    @app.patch('/api/booking-drafts/{draft_id}', tags=['草稿與報價'])
    def update_draft(draft_id: str, body: DraftInput, request: Request, conn: DB, uid: UID):
        lock(conn, 'owner:' + uid)
        row = owned(conn, 'booking_drafts', draft_id, uid, True)
        data = payload(body)
        # A repeat of an already committed identical PATCH is safe without extending anything.
        if row['payload'] == data:
            return response({'draftId': draft_id, 'version': row['version']})
        if body.version != row['version']:
            fail('草稿版本已更新，請重新讀取。')
        active = conn.execute(text(f'SELECT 1 FROM resource_holds h WHERE h.draft_id=:id AND {ACTIVE}'), {'id': draft_id, 'now': instant(request)}).first()
        if active:
            fail('此草稿仍有保留，請先取消保留再修改。')
        catalog_snapshot(conn, request, data)
        conn.execute(text('UPDATE booking_drafts SET payload=CAST(:data AS jsonb),version=version+1,updated_at=:now WHERE id=:id'), {'data': json.dumps(data), 'now': instant(request), 'id': draft_id})
        return response({'draftId': draft_id, 'version': row['version'] + 1})

    @app.post('/api/pricing/quote', tags=['草稿與報價'])
    def price(body: QuoteInput, request: Request, conn: DB, uid: UID):
        lock(conn, 'owner:' + uid)
        draft = owned(conn, 'booking_drafts', body.draftId, uid, True)
        if body.version != draft['version']:
            fail('草稿已變更，請重新取得報價。')
        snapshot, starts = catalog_snapshot(conn, request, draft['payload'])
        now = instant(request)
        identifier = secrets.token_urlsafe(32)
        row = conn.execute(text('''INSERT INTO pricing_quotes(id,owner_uid,draft_id,draft_version,snapshot,total,line_items,created_at,expires_at) VALUES
          (:id,:uid,:draft,:version,CAST(:snapshot AS jsonb),:total,CAST(:items AS jsonb),:now,:expires) RETURNING *'''),
          {'id': identifier, 'uid': uid, 'draft': draft['id'], 'version': draft['version'], 'snapshot': json.dumps(snapshot),
           'total': snapshot['total'], 'items': json.dumps(snapshot['lineItems']), 'now': now, 'expires': min(now + timedelta(minutes=10), starts)}).mappings().one()
        return response(quote_result(row))

    @app.post('/api/availability/holds', tags=['資源保留'])
    def create_hold(body: HoldInput, request: Request, conn: DB, uid: UID,
                    key: Annotated[str | None, Header(alias='Idempotency-Key')] = None):
        key = key_value(key)
        hashed = digest(body.model_dump())
        lock(conn, 'owner:' + uid)
        previous = conn.execute(text('SELECT * FROM resource_holds WHERE owner_uid=:uid AND request_key=:key'), {'uid': uid, 'key': key}).mappings().first()
        if previous:
            if previous['request_hash'] != hashed:
                fail('相同請求識別不能用於不同保留。')
            return response(hold_result(conn, request, previous))
        draft = owned(conn, 'booking_drafts', body.draftId, uid, True)
        quote = owned(conn, 'pricing_quotes', body.quoteToken, uid)
        if quote['draft_id'] != draft['id'] or quote['draft_version'] != draft['version']:
            fail('報價與草稿版本不符，請重新報價。')
        data = draft['payload']
        lock(conn, 'day:' + data['storeId'] + ':' + data['date'])
        now = instant(request)  # After lock acquisition, never the old request arrival time.
        if quote['expires_at'] <= now:
            fail('報價已到期，請重新取得正式報價。')
        if not data['acceptedPolicy']:
            fail('請先確認取消退款政策。', 422)
        existing = conn.execute(text('SELECT * FROM resource_holds WHERE quote_id=:id'), {'id': quote['id']}).mappings().first()
        if existing:
            if hold_result(conn, request, existing)['status'] != 'HELD':
                fail('此報價已使用，請重新取得正式報價。')
            fail('此報價已有保留，請使用原保留查詢，勿重新建立。')
        if conn.execute(text(f'SELECT 1 FROM resource_holds h WHERE h.draft_id=:id AND {ACTIVE}'), {'id': draft['id'], 'now': now}).first():
            fail('此草稿已有有效保留，請使用原保留或先取消。')
        snapshot, starts = catalog_snapshot(conn, request, data)
        if snapshot != quote['snapshot']:
            fail('商品或價格已變更，請重新取得正式報價。')
        check_resources(conn, request, snapshot)
        now = instant(request)
        if quote['expires_at'] <= now or starts <= now:
            fail('報價已到期或場次已開始，請重新取得報價。')
        # A strict all-or-nothing transaction: no rows are written before all checks succeed.
        identifier = secrets.token_urlsafe(24)
        row = conn.execute(text('''INSERT INTO resource_holds VALUES
          (:id,:uid,:draft,:quote,:store,:day,:slot,:party,'HELD',:key,:hash,:now,:expiry) RETURNING *'''),
          {'id': identifier, 'uid': uid, 'draft': draft['id'], 'quote': quote['id'], 'store': data['storeId'],
           'day': date.fromisoformat(data['date']), 'slot': data['slot'], 'party': len(data['participants']),
           'key': key, 'hash': hashed, 'now': now, 'expiry': min(now + timedelta(minutes=10), starts)}).mappings().one()
        for item in snapshot['resources']:
            conn.execute(text('INSERT INTO hold_items VALUES (:hold,:kind,:resource,:quantity)'),
                         {'hold': identifier, 'kind': item['kind'], 'resource': item['resourceId'], 'quantity': item['quantity']})
        return response(hold_result(conn, request, row))

    @app.get('/api/availability/holds/{hold_id}', tags=['資源保留'])
    def get_hold(hold_id: str, request: Request, conn: DB, uid: UID):
        return response(hold_result(conn, request, owned(conn, 'resource_holds', hold_id, uid)))

    @app.delete('/api/availability/holds/{hold_id}', tags=['資源保留'])
    def release_hold(hold_id: str, request: Request, conn: DB, uid: UID):
        lock(conn, 'owner:' + uid)
        row = owned(conn, 'resource_holds', hold_id, uid)
        lock(conn, 'day:' + row['store_id'] + ':' + row['date'].isoformat())
        if row['status'] in ('PAYMENT_PENDING', 'CONFIRMED'):
            fail('交易待確認或已成立，不能直接釋放資源。')
        conn.execute(text("UPDATE resource_holds SET status='RELEASED' WHERE id=:id AND status='HELD'"), {'id': hold_id})
        return response(hold_result(conn, request, owned(conn, 'resource_holds', hold_id, uid)))
