"""Catalog, member reservations, Sandbox transactions and scoped store operations."""
from contextlib import asynccontextmanager
import asyncio
from datetime import date, datetime, time, timedelta
import logging
import os
import re
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import Connection, MetaData, select, text
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.check_database import EXPECTED_TABLES
from app.database import get_engine

JAPAN = ZoneInfo('Asia/Tokyo')
CAPABILITIES = {'catalogRead': True, 'booking': True, 'orderRead': True, 'quote': True,
                'inventoryHold': True, 'bookingDraft': True, 'payment': False, 'aiGeneration': False,
                'cancellation': True, 'voucher': True, 'account':True, 'looks':True}
City = Literal['tokyo', 'kyoto']
Identifier = Annotated[str | None, Query(min_length=1, max_length=100)]


def public(value):
    if isinstance(value, dict):
        return {re.sub(r'_([a-z])', lambda m: m[1].upper(), k): public(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [public(v) for v in value]
    if isinstance(value, time):
        return value.isoformat(timespec='minutes')
    if isinstance(value, date):
        return value.isoformat()
    return value


def response(data, **meta):
    from app.tappay import TapPay
    ai_enabled = False
    if os.environ.get('TRY_ON_ENABLED') == 'true':
        from app.try_on import enabled as try_on_enabled
        ai_enabled = try_on_enabled()
    capabilities = {**CAPABILITIES, 'payment': TapPay().enabled,'voucher':len(os.environ.get('VOUCHER_SIGNING_SECRET',''))>=32,
                    'aiGeneration': ai_enabled, 'mcp': os.environ.get('MCP_ENABLED') == 'true'}
    return {'data': public(data), 'meta': {'isDemo': True, 'currency': 'TWD',
            'timezone': 'Asia/Tokyo', 'capabilities': capabilities, **meta}}


def connection(request: Request):
    with request.app.state.engine.connect() as conn:
        with conn.begin():
            # Even accidental SQL mutations in GET handlers must be rejected.
            conn.execute(text('SET TRANSACTION READ ONLY'))
            yield conn


DB = Annotated[Connection, Depends(connection)]


def tables(request):
    return request.app.state.metadata.tables


def active_row(conn, table, identifier):
    row = conn.execute(select(table).where(table.c.id == identifier, table.c.is_active)).mappings().first()
    if row is None:
        raise HTTPException(404, '查無資料或資料已停用。')
    return dict(row)


def related_ids(conn, target, relation, key, owner_key, owner_id):
    return list(conn.execute(select(relation.c[key]).join(target, target.c.id == relation.c[key]).where(
        relation.c[owner_key] == owner_id, target.c.is_active).order_by(relation.c[key])).scalars())


def plan_data(conn, t, row):
    result = dict(row)
    pid = result['id']
    result['store_ids'] = related_ids(conn, t['stores'], t['plan_stores'], 'store_id', 'plan_id', pid)
    result['cities'] = list(conn.execute(select(t['stores'].c.city).join(t['plan_stores']).where(
        t['plan_stores'].c.plan_id == pid, t['stores'].c.is_active).distinct().order_by(t['stores'].c.city)).scalars())
    for relation_name, target_name, key, prefix in (
        ('plan_belts', 'belts', 'belt_id', 'belt'),
        ('plan_photography_options', 'photography_options', 'photography_option_id', 'photography_option'),
    ):
        relation, target = t[relation_name], t[target_name]
        rows = conn.execute(select(relation.c[key], relation.c.is_included).join(
            target, target.c.id == relation.c[key]).where(relation.c.plan_id == pid, target.c.is_active)
            .order_by(relation.c[key])).all()
        result['included_' + prefix + '_ids'] = [r[0] for r in rows if r[1]]
        result['optional_' + prefix + '_ids'] = [r[0] for r in rows if not r[1]]
    return result


def create_app(engine=None, clock=None, identity_verifier=None, payment_gateway=None):
    owns_engine = engine is None

    @asynccontextmanager
    async def lifespan(app):
        app.state.engine = engine if engine is not None else get_engine()
        from app.retention import apply_deletions,expire_backups
        apply_deletions(app.state.engine)
        expire_backups(datetime.now(ZoneInfo('UTC')))
        metadata = MetaData()
        metadata.reflect(bind=app.state.engine, only=sorted(EXPECTED_TABLES))
        app.state.metadata = metadata
        from app.identity import verify_current_member
        app.state.identity_verifier = identity_verifier or verify_current_member
        from app.tappay import TapPay
        app.state.payment_gateway = payment_gateway if payment_gateway is not None else TapPay()
        app.state.clock = clock or (lambda: datetime.now(JAPAN))
        from app.booking_schedule import ensure_schedule
        # Fill before accepting requests; GET handlers remain strictly read-only.
        await asyncio.to_thread(ensure_schedule, app.state.engine, app.state.clock())
        async def roll_schedule():
            filled_day = app.state.clock().astimezone(JAPAN).date()
            while True:
                await asyncio.sleep(60)
                now = app.state.clock().astimezone(JAPAN)
                if now.date() != filled_day:
                    try:
                        if await asyncio.to_thread(ensure_schedule, app.state.engine, now):
                            filled_day = now.date()
                    except Exception as exc:
                        logging.getLogger(__name__).error('Schedule rollover deferred: %s', type(exc).__name__)
        schedule_task = asyncio.create_task(roll_schedule())
        try:
            yield
        finally:
            schedule_task.cancel()
            try:
                await schedule_task
            except asyncio.CancelledError:
                pass
            if owns_engine:
                app.state.engine.dispose()

    app = FastAPI(title='KINU TABI 預約與門市 API', version='0.4.0', lifespan=lifespan,
                  description='本機教學示範目錄、台幣正式報價、資源保留、Sandbox 付款與本人預約查核；正式金流與 AI 尚未啟用。')
    app.add_middleware(CORSMiddleware,
                       allow_origins=['http://127.0.0.1:5173', 'http://localhost:5173'],
                       allow_methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE'], allow_headers=['Accept', 'Content-Type', 'Authorization', 'Idempotency-Key'])

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request, exc):
        codes = {401: 'UNAUTHENTICATED', 403: 'EMAIL_NOT_VERIFIED', 409: 'CONFLICT', 404: 'NOT_FOUND', 405: 'METHOD_NOT_ALLOWED', 422: 'INVALID_QUERY'}
        return JSONResponse(status_code=exc.status_code, headers=exc.headers,
                            content={'error': {'code': codes.get(exc.status_code, 'REQUEST_ERROR'),
                                               'message': str(exc.detail)}})

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        details = [{'field': '.'.join(str(v) for v in e['loc']), 'message': e['msg']} for e in exc.errors()]
        return JSONResponse(status_code=422, content={'error': {'code': 'INVALID_QUERY',
                            'message': '資料格式或範圍不正確，請檢查輸入。', 'details': details}})

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request, exc):
        # No driver error strings, SQL parameters or connection credentials in responses/logs.
        logging.getLogger(__name__).error('Database query failed: %s', type(exc).__name__)
        return JSONResponse(status_code=503, content={'error': {'code': 'DATABASE_UNAVAILABLE',
                            'message': '資料服務暫時無法使用，請稍後重試。'}})

    @app.get('/api/health', tags=['狀態'])
    def health(conn: DB):
        conn.execute(text('SELECT 1'))
        revision = conn.execute(text('SELECT version_num FROM alembic_version')).scalar_one()
        return response({'status': 'ok', 'database': 'connected', 'schemaVersion': revision})

    @app.get('/api/stores', tags=['門市'])
    def stores(request: Request, conn: DB, city: City | None = None):
        table = tables(request)['stores']
        query = select(table).where(table.c.is_active)
        if city:
            query = query.where(table.c.city == city)
        return response([dict(r) for r in conn.execute(query.order_by(table.c.id)).mappings()])

    @app.get('/api/stores/{store_id}', tags=['門市'])
    def store_detail(store_id: str, request: Request, conn: DB):
        return response(active_row(conn, tables(request)['stores'], store_id))

    @app.get('/api/plans', tags=['方案'])
    def plans(request: Request, conn: DB, city: City | None = None, storeId: Identifier = None,
              kind: Literal['SINGLE', 'COUPLE'] | None = None,
              keyword: Annotated[str | None, Query(max_length=100)] = None):
        t = tables(request)
        p, rel, s = t['plans'], t['plan_stores'], t['stores']
        eligible = select(rel.c.plan_id).join(s, s.c.id == rel.c.store_id).where(s.c.is_active)
        if city:
            eligible = eligible.where(s.c.city == city)
        if storeId:
            active_row(conn, s, storeId)
            eligible = eligible.where(s.c.id == storeId)
        query = select(p).where(p.c.is_active, p.c.id.in_(eligible))
        if kind:
            query = query.where(p.c.kind == kind)
        if keyword:
            query = query.where(p.c.name.contains(keyword, autoescape=True))
        return response([plan_data(conn, t, r) for r in conn.execute(query.order_by(p.c.sort_order, p.c.id)).mappings()])

    @app.get('/api/plans/{plan_id}', tags=['方案'])
    def plan_detail(plan_id: str, request: Request, conn: DB):
        t = tables(request)
        result = plan_data(conn, t, active_row(conn, t['plans'], plan_id))
        if not result['store_ids']:
            raise HTTPException(404, '此方案目前無適用門市。')
        return response(result)

    @app.get('/api/kimonos', tags=['商品'])
    def kimonos(request: Request, conn: DB, gender: Literal['FEMALE', 'MALE'] | None = None,
                storeId: Identifier = None):
        t = tables(request)
        k = t['kimonos']
        query = select(k).where(k.c.is_active)
        if gender:
            query = query.where(k.c.gender == gender)
        if storeId:
            active_row(conn, t['stores'], storeId)
            inv = t['kimono_inventory']
            query = query.where(k.c.id.in_(select(inv.c.kimono_id).where(inv.c.store_id == storeId)))
        return response([dict(r) for r in conn.execute(query.order_by(k.c.id)).mappings()])

    @app.get('/api/kimonos/{kimono_id}', tags=['商品'])
    def kimono_detail(kimono_id: str, request: Request, conn: DB):
        return response(active_row(conn, tables(request)['kimonos'], kimono_id))

    @app.get('/api/belts', tags=['商品'])
    @app.get('/api/accessories', tags=['商品'], description='舊路徑相容；僅支援 BELT，沒有其他配件。')
    def belts(request: Request, conn: DB, category: Literal['BELT'] = 'BELT',
              storeId: Identifier = None, kimonoId: Identifier = None):
        t = tables(request)
        if storeId:
            active_row(conn, t['stores'], storeId)
        if kimonoId:
            kimono = active_row(conn, t['kimonos'], kimonoId)
            if kimono['gender'] == 'MALE':
                return response([])
        b = t['belts']
        query = select(b).where(b.c.is_active)
        if storeId:
            inv = t['belt_inventory']
            query = query.where(b.c.id.in_(select(inv.c.belt_id).where(inv.c.store_id == storeId)))
        return response([dict(r) for r in conn.execute(query.order_by(b.c.id)).mappings()])

    @app.get('/api/photography-options', tags=['攝影'])
    def photography(request: Request, conn: DB, storeId: Identifier = None):
        t = tables(request)
        p, rel = t['photography_options'], t['photography_option_stores']
        eligible = select(rel.c.photography_option_id).join(t['stores'], t['stores'].c.id == rel.c.store_id).where(t['stores'].c.is_active)
        if storeId:
            active_row(conn, t['stores'], storeId)
            eligible = eligible.where(rel.c.store_id == storeId)
        query = select(p).where(p.c.is_active, p.c.id.in_(eligible)).order_by(p.c.id)
        result = []
        for row in conn.execute(query).mappings():
            item = dict(row)
            item['store_ids'] = related_ids(conn, t['stores'], rel, 'store_id', 'photography_option_id', item['id'])
            result.append(item)
        return response(result)

    @app.get('/api/booking-window', tags=['接待排程'])
    def booking_dates(request: Request):
        from app.booking_schedule import booking_window
        return response(booking_window(request.app.state.clock()))

    @app.get('/api/stores/{store_id}/availability', tags=['接待排程'])
    def availability(store_id: str, request: Request, conn: DB,
                     from_date: Annotated[date | None, Query(alias='from')] = None,
                     to_date: Annotated[date | None, Query(alias='to')] = None,
                     partySize: Annotated[int, Query(ge=1, le=3)] = 1):
        t = tables(request)
        store = active_row(conn, t['stores'], store_id)
        now = request.app.state.clock().astimezone(JAPAN)
        start = from_date or now.date()
        end = to_date or (start + timedelta(days=29))
        if not 0 <= (end - start).days < 30:
            raise HTTPException(422, '起訖日期需依序排列，且一次最多查詢 30 天。')
        from app.booking_schedule import booking_window
        window = booking_window(now)
        first_open, last_open = date.fromisoformat(window['from']), date.fromisoformat(window['through'])
        s = t['slots']
        query = select(s).where(s.c.store_id == store_id, s.c.is_active,
                                s.c.date.between(start, end), s.c.capacity >= partySize)
        from app.booking import usage
        usage_by_day = {}
        result = []
        for row in conn.execute(query.order_by(s.c.date, s.c.start_time)).mappings():
            day, clock = row['date'], row['start_time']
            if not first_open <= day <= last_open:
                continue
            if day.weekday() in store['weekly_closed_days'] or day in store['special_closures']:
                continue
            if not store['opening_time'] <= clock <= store['last_dressing_time']:
                continue
            if datetime.combine(day, clock, tzinfo=JAPAN) <= now:
                continue
            if day not in usage_by_day:
                usage_by_day[day] = usage(conn, store_id, day, now)[1]
            remaining = max(0, row['capacity'] - usage_by_day[day].get(row['id'], 0))
            if remaining < partySize:
                continue
            item = dict(row)
            label = clock.isoformat(timespec='minutes')
            item.update(label=label if start == end else day.isoformat() + ' ' + label,
                        capacity_sufficient=True, remaining_capacity=remaining, booking_enabled=True)
            result.append(item)
        # Empty results must distinguish date policy, missing schedules and capacity.
        all_rows = conn.execute(select(s).where(s.c.store_id == store_id, s.c.date.between(start, end))).mappings().all()
        statuses = []
        for offset in range((end-start).days+1):
            day = start + timedelta(days=offset)
            rows = [r for r in all_rows if r['date'] == day]
            available = sum(r['date'] == day for r in result)
            if day < first_open:
                status = 'PAST'
            elif day > last_open:
                status = 'NOT_OPEN'
            elif day.weekday() in store['weekly_closed_days'] or day in store['special_closures']:
                status = 'CLOSED'
            elif not rows:
                status = 'NOT_SCHEDULED'
            elif available:
                status = 'AVAILABLE'
            elif not any(r['is_active'] and store['opening_time'] <= r['start_time'] <= store['last_dressing_time'] for r in rows):
                status = 'CLOSED'
            elif not any(r['is_active'] and datetime.combine(day,r['start_time'],tzinfo=JAPAN)>now and store['opening_time'] <= r['start_time'] <= store['last_dressing_time'] for r in rows):
                status = 'ENDED'
            else:
                status = 'FULL'
            statuses.append({'date': day.isoformat(), 'status': status, 'availableSlotCount': available})
        return response(result, bookingWindow=window, days=statuses, availabilityType='LIVE_HOLD_AVAILABILITY',
                        message='已扣除有效保留；查詢本身不保留資源，確認報價時仍會重新檢查全員庫存與名額。')

    @app.get('/api/stores/{store_id}/inventory', tags=['資源庫存'])
    def inventory(store_id: str, request: Request, conn: DB,
                  day: Annotated[date, Query(alias='date')]):
        from app.booking import usage
        t = tables(request)
        active_row(conn, t['stores'], store_id)
        used, _ = usage(conn, store_id, day, request.app.state.clock())
        result = []
        for table_name, target_name, key, kind in (
            ('kimono_inventory', 'kimonos', 'kimono_id', 'KIMONO'),
            ('belt_inventory', 'belts', 'belt_id', 'BELT')):
            inv, target = t[table_name], t[target_name]
            for row in conn.execute(select(inv).join(target, target.c.id == inv.c[key]).where(
                    inv.c.store_id == store_id, target.c.is_active).order_by(inv.c[key])).mappings():
                count = used.get((kind, row[key]), 0)
                from app.operations import usable_quantity
                eligible=usable_quantity(conn,kind,row[key],store_id,day,row['quantity'])
                result.append({'kind': kind, 'resource_id': row[key], 'quantity': row['quantity'],
                               'remaining_quantity': max(0, eligible - count)})
        return response(result, date=day.isoformat(), message='同門市按日計算；查詢不保留商品。')

    from app.booking import install
    install(app)
    from app.orders import install as install_orders
    install_orders(app)
    from app.lifecycle import install as install_lifecycle
    install_lifecycle(app)
    from app.refunds import install as install_refunds
    install_refunds(app)
    from app.operations import install as install_operations
    install_operations(app)
    from app.catalog_admin import install as install_catalog_admin
    install_catalog_admin(app)
    from app.accounts import install as install_accounts
    install_accounts(app)
    from app.looks import install as install_looks
    install_looks(app)
    if os.environ.get('TRY_ON_ENABLED') == 'true':
        from app.try_on import install as install_try_on
        install_try_on(app)
    if os.environ.get('MCP_ENABLED') == 'true':
        from app.mcp_identity import install as install_mcp
        install_mcp(app)
    return app


app = create_app()
