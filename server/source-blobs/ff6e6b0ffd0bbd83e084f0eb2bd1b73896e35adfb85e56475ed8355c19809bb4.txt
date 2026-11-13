"""Physical inventory, rentals and bounded store operations."""
from datetime import date, datetime, timedelta
import secrets
from typing import Annotated, Literal

from fastapi import Depends, Request
from pydantic import Field, StrictBool
from sqlalchemy import text

from app.booking import Model, Id, fail, lock, usage
from app.lifecycle import audit, locked_booking, scope, staff, booking_day_end
from app.rental_state import returned_units, outstanding_units, active_rental, future_impacts, JAPAN


def sync_units(conn):
    for table,key,kind in [('kimono_inventory','kimono_id','KIMONO'),('belt_inventory','belt_id','BELT')]:
        for row in conn.execute(text(f'SELECT store_id,{key} resource_id,quantity FROM {table}')).mappings().all():
            count=conn.execute(text('SELECT count(*) FROM inventory_units WHERE store_id=:store AND resource_id=:resource AND kind=:kind'),
                {'store':row['store_id'],'resource':row['resource_id'],'kind':kind}).scalar_one()
            for n in range(count,row['quantity']):
                conn.execute(text('INSERT INTO inventory_units(id,store_id,kind,resource_id) VALUES (:id,:store,:kind,:resource)'),
                    {'id':f"{kind}-{row['store_id']}-{row['resource_id']}-{n+1:03}",'store':row['store_id'],'kind':kind,'resource':row['resource_id']})


def allocate_units(conn,booking):
    if conn.execute(text('SELECT 1 FROM unit_allocations WHERE booking_no=:id'),{'id':booking['booking_no']}).first(): return
    store=booking['snapshot']['storeId'];day=date.fromisoformat(booking['snapshot']['date'])
    items=conn.execute(text('SELECT * FROM hold_items WHERE hold_id=:id'),{'id':booking['hold_id']}).mappings().all()
    for item in items:
        units=list(conn.execute(text('''SELECT id FROM inventory_units u WHERE store_id=:store AND kind=:kind
          AND resource_id=:resource AND status='AVAILABLE' AND NOT EXISTS
          (SELECT 1 FROM unit_allocations a WHERE a.unit_id=u.id AND a.date=:day AND NOT released)
          ORDER BY id FOR UPDATE'''),{'store':store,'kind':item['kind'],'resource':item['resource_id'],'day':day}).scalars())
        if len(units)<item['quantity']: fail('實體庫存分配不足，需要查核付款與退款。')
        for unit in units[:item['quantity']]:
            conn.execute(text('INSERT INTO unit_allocations VALUES (:booking,:unit,:day,false)'),{'booking':booking['booking_no'],'unit':unit,'day':day})


def usable_quantity(conn,kind,resource,store,day,fallback):
    blocked=conn.execute(text('''SELECT count(*) FROM inventory_units u WHERE kind=:kind AND resource_id=:resource
      AND store_id=:store AND status<>'AVAILABLE' AND NOT EXISTS
      (SELECT 1 FROM unit_allocations a WHERE a.unit_id=u.id AND a.date=:day AND NOT released)'''),
      {'kind':kind,'resource':resource,'store':store,'day':day}).scalar_one()
    return max(0,fallback-blocked)


def dated_unit_reservations(conn, rows, day, now):
    """Display each promise once; pending holds use remaining units, never every copy."""
    from app.booking import ACTIVE
    result={row['id']:[] for row in rows}
    if not rows:return result
    stores=sorted({row['store_id'] for row in rows})
    allocated=list(conn.execute(text("""SELECT a.unit_id,a.booking_no,u.store_id,u.kind,u.resource_id
      FROM unit_allocations a JOIN inventory_units u ON u.id=a.unit_id
      WHERE u.store_id=ANY(:stores) AND a.date=:day AND NOT a.released"""),{'stores':stores,'day':day}).mappings())
    occupied={a['unit_id'] for a in allocated}
    promises=conn.execute(text(f"""SELECT h.id,h.store_id,i.kind,i.resource_id,i.quantity,h.status,h.expires_at,
      b.booking_no,b.status booking_status FROM resource_holds h JOIN hold_items i ON i.hold_id=h.id
      LEFT JOIN bookings b ON b.hold_id=h.id WHERE h.store_id=ANY(:stores) AND h.date=:day AND {ACTIVE}
      ORDER BY h.created_at,h.id,i.kind,i.resource_id"""),{'stores':stores,'day':day,'now':now}).mappings().all()
    for promise in promises:
        matches=[a['unit_id'] for a in allocated if a['booking_no']==promise['booking_no']
          and (a['store_id'],a['kind'],a['resource_id'])==(promise['store_id'],promise['kind'],promise['resource_id'])]
        # Hidden legacy/test units still fulfil their own promise; do not duplicate it on live stock.
        remaining=max(0,promise['quantity']-len(matches))
        candidates=[r['id'] for r in rows if r['status']=='AVAILABLE' and r['id'] not in occupied
          and (r['store_id'],r['kind'],r['resource_id'])==(promise['store_id'],promise['kind'],promise['resource_id'])]
        selected=matches+candidates[:remaining]
        for identifier in selected:
            occupied.add(identifier)
            if identifier in result:result[identifier].append({**promise,'quantity':1})
    return result


def check_inventory_reduction(conn, row, day, now):
    """Keep assigned pieces and sufficient spare capacity for every promised date."""
    from app.booking import ACTIVE
    args={'id':row['id'],'store':row['store_id'],'kind':row['kind'],'resource':row['resource_id'],'day':day,'now':now}
    assigned=conn.execute(text("""SELECT 1 FROM unit_allocations a JOIN bookings b ON b.booking_no=a.booking_no
      WHERE a.unit_id=:id AND a.date>=:day AND NOT a.released
      AND b.status IN ('CONFIRMED','CHECKED_IN','REDEEMED','RENTED') LIMIT 1"""),args).first()
    if assigned:fail('這件衣服已分配給預約，不能送整備；請選其他未被預訂的衣服。')
    table,key=('kimono_inventory','kimono_id') if row['kind']=='KIMONO' else ('belt_inventory','belt_id')
    total=conn.execute(text(f'SELECT quantity FROM {table} WHERE store_id=:store AND {key}=:resource FOR UPDATE'),args).scalar_one()
    promises=conn.execute(text(f"""SELECT h.date,sum(i.quantity) quantity FROM resource_holds h
      JOIN hold_items i ON i.hold_id=h.id WHERE h.store_id=:store AND i.kind=:kind AND i.resource_id=:resource
      AND h.date>=:day AND {ACTIVE} GROUP BY h.date"""),args).mappings().all()
    for promise in promises:
        blocked=conn.execute(text("""SELECT count(*) FROM inventory_units u WHERE u.store_id=:store
          AND u.kind=:kind AND u.resource_id=:resource AND (u.status<>'AVAILABLE' OR u.id=:id)
          AND NOT EXISTS (SELECT 1 FROM unit_allocations a WHERE a.unit_id=u.id AND a.date=:date AND NOT a.released)"""),
          {**args,'date':promise['date']}).scalar_one()
        if total-blocked<promise['quantity']:fail('送整備後，剩餘件數不足以供應已預約或付款保留的訂單。')


def photography_usage(conn,store,day,now):
    from app.booking import ACTIVE
    return dict(conn.execute(text(f'''SELECT h.slot_id,sum(h.party_size) FROM resource_holds h
      JOIN pricing_quotes q ON q.id=h.quote_id WHERE h.store_id=:store AND h.date=:day AND {ACTIVE}
      AND CASE WHEN q.snapshot ? 'photographyOptionIds'
        THEN q.snapshot->'photographyOptionIds' @> '["photo-outdoor"]'::jsonb
        ELSE (COALESCE((q.snapshot->'draft'->>'photography')::boolean,false) OR q.snapshot->'draft'->>'planId'='plan-outdoor') END
      AND NOT EXISTS (SELECT 1 FROM bookings b JOIN booking_cancellations c ON c.booking_no=b.booking_no
        WHERE b.hold_id=h.id AND c.kind='WEATHER') GROUP BY h.slot_id'''),{'store':store,'day':day,'now':now}).all())


def query_day(value,now):
    try:return date.fromisoformat(value) if value else now.date()
    except ValueError:fail('日期格式無效。',422)


class RentalInput(Model):
    inventoryIds: Annotated[list[Id],Field(min_length=1,max_length=6)]
    handedAt: Annotated[str,Field(max_length=40)] | None = None
    reason: Annotated[str,Field(max_length=500)] = ""


class ReturnInput(Model):
    returned: StrictBool
    inventoryIds: Annotated[list[Id],Field(min_length=1,max_length=6)] | None = None
    condition: Literal['CLEANING','MAINTENANCE','INACTIVE'] = 'CLEANING'
    reason: Annotated[str,Field(max_length=500)] = ''


class ServiceCloseInput(Model):
    noItemsHanded: StrictBool
    reason: Annotated[str,Field(min_length=1,max_length=500)]


class InventoryState(Model):
    status: Literal['AVAILABLE','CLEANING','MAINTENANCE','INACTIVE']
    reason: Annotated[str,Field(min_length=1,max_length=500)]


class InventoryCreate(Model):
    storeId: Id
    name: Id
    kimonoId: Id | None = None
    beltId: Id | None = None
    status: Literal['AVAILABLE']='AVAILABLE'


class TransferInput(Model):
    inventoryId: Id
    toStoreId: Id
    reason: Annotated[str,Field(min_length=1,max_length=500)]


class SlotPatch(Model):
    capacity: Annotated[int,Field(ge=0,le=100)] | None=None
    photographyCapacity: Annotated[int,Field(ge=0,le=100)] | None=None
    isActive: StrictBool | None=None


def install(app):
    from app.inventory_alerts import install_routes
    install_routes(app)
    from app.main import response
    STAFF=Annotated[dict,Depends(staff)]

    @app.get('/api/admin/inventory')
    @app.get('/api/admin/inventory/{identifier}')
    def inventory(request: Request,actor: STAFF,identifier: str|None=None,date: str|None=None,storeId: str|None=None,current: bool=False):
        from app.booking import ACTIVE
        day=query_day(date,request.app.state.clock());now=request.app.state.clock()
        stores=[g['store_id'] for g in actor['grants']]
        if storeId:
            scope(actor,storeId);stores=[storeId]
        with request.app.state.engine.connect() as conn:
            rows=conn.execute(text('''SELECT u.*,COALESCE(k.name,b.name) name,s.name store_name,
              COALESCE(k.outfit_preview_url,k.image_url,b.image_url) image_url,k.gender,
              COALESCE(k.is_active,b.is_active,false) product_active FROM inventory_units u
              LEFT JOIN kimonos k ON u.kind='KIMONO' AND k.id=u.resource_id
              LEFT JOIN belts b ON u.kind='BELT' AND b.id=u.resource_id JOIN stores s ON s.id=u.store_id
              WHERE u.store_id=ANY(:stores) AND (CAST(:id AS text) IS NULL OR u.id=:id)
              AND (NOT :current OR (COALESCE(k.is_active,b.is_active,false) AND u.id NOT LIKE 'TEST-%')) ORDER BY u.store_id,u.id'''),
              {'stores':stores,'id':identifier,'current':current}).mappings().all()
            assigned_reservations=dated_unit_reservations(conn,rows,day,now) if current else None
            output=[]
            for row in rows:
                args={'id':row['id'],'store':row['store_id'],'kind':row['kind'],'resource':row['resource_id'],'day':day,'now':now}
                allocations=[dict(r) for r in conn.execute(text('''SELECT a.booking_no,a.date,CASE WHEN EXISTS(SELECT 1 FROM operation_audits e WHERE e.target_id=b.booking_no AND e.action='SERVICE_CLOSED') THEN 'SERVICE_ENDED' ELSE b.status END status,a.released FROM unit_allocations a
                  JOIN bookings b ON b.booking_no=a.booking_no WHERE a.unit_id=:id ORDER BY a.date DESC'''),args).mappings()]
                reservations=[dict(r) for r in conn.execute(text(f'''SELECT h.status,h.expires_at,b.booking_no,i.quantity
                  FROM resource_holds h JOIN hold_items i ON i.hold_id=h.id LEFT JOIN bookings b ON b.hold_id=h.id
                  WHERE h.store_id=:store AND h.date=:day AND i.kind=:kind AND i.resource_id=:resource AND {ACTIVE}
                  ORDER BY h.created_at'''),args).mappings()]
                if assigned_reservations is not None:reservations=assigned_reservations[row['id']]
                rentals=[dict(r) for r in conn.execute(text('SELECT * FROM rental_records WHERE :id=ANY(unit_ids) ORDER BY started_at DESC'),args).mappings()]
                for rental in rentals:
                    rental['returned_at']=returned_units(conn,rental).get(row['id'])
                    rental['overdue']=not rental['returned_at'] and now.astimezone(JAPAN).date()>rental['started_at'].astimezone(JAPAN).date()
                impacts=future_impacts(conn,row['id'],now) if row['status']!='AVAILABLE' else []
                audits=[dict(r) for r in conn.execute(text("SELECT action,details,created_at FROM operation_audits WHERE target_id=:id AND store_id=:store ORDER BY created_at DESC"),args).mappings()]
                reserved=bool(reservations) or any(a['date']==day and not a['released'] for a in allocations)
                state='UNAVAILABLE' if row['status']!='AVAILABLE' else 'RESERVED' if reserved else 'AVAILABLE'
                output.append({**row,'inventoryId':row['id'],'allocations':allocations,'reservations':reservations,
                  'rentals':rentals,'affectedBookings':impacts,'audits':audits,'availability':state,'availableOnDate':state=='AVAILABLE','queryDate':day})
            if identifier:
                if not output: fail('查無授權門市庫存。',404)
                return response(output[0])
            return response(output)

    @app.patch('/api/admin/inventory/{identifier}')
    def update_inventory(identifier: str,body: InventoryState,request: Request,actor: STAFF):
        with request.app.state.engine.begin() as conn:
            conn.execute(text('LOCK TABLE inventory_units IN EXCLUSIVE MODE'))
            lock(conn,'inventory:'+identifier)
            row=conn.execute(text('SELECT * FROM inventory_units WHERE id=:id FOR UPDATE'),{'id':identifier}).mappings().first()
            if not row: fail('查無庫存。',404)
            scope(actor,row['store_id'])
            if row['status']=='RENTED' or active_rental(conn,identifier): fail('出借中商品必須先逐件登記歸還。')
            if not body.reason.strip(): fail('請填寫實際整備或維修原因。',422)
            # Actual damage must be recordable even when future bookings exist.
            impacts=future_impacts(conn,identifier,request.app.state.clock()) if body.status!='AVAILABLE' else []
            conn.execute(text('UPDATE inventory_units SET status=:status WHERE id=:id'),{'id':identifier,'status':body.status})
            if body.status=='AVAILABLE':
                conn.execute(text("""UPDATE bookings b SET status='COMPLETED' WHERE status='RETURNED'
                  AND EXISTS (SELECT 1 FROM unit_allocations a WHERE a.booking_no=b.booking_no AND a.unit_id=:id)
                  AND NOT EXISTS (SELECT 1 FROM unit_allocations a JOIN inventory_units u ON u.id=a.unit_id
                    WHERE a.booking_no=b.booking_no AND u.status<>'AVAILABLE')"""),{'id':identifier})
            audit(conn,actor['uid'],row['store_id'],'INVENTORY_STATE',identifier,request.app.state.clock(),old=row['status'],new=body.status,reason=body.reason)
            return response({'status':body.status,'affectedBookings':impacts,'message':'已記錄實物狀態；有後續預約，請確認換件或聯絡客人。' if impacts else '已更新實物狀態。'})

    @app.get('/api/admin/inventory-summary')
    def inventory_summary(request: Request,actor: STAFF,date: str|None=None):
        from app.booking import ACTIVE
        day=query_day(date,request.app.state.clock());now=request.app.state.clock();output=[]
        with request.app.state.engine.connect() as conn:
            for grant in actor['grants']:
                store=grant['store_id']
                resources,_=usage(conn,store,day,now)
                for table,key,kind,target in [('kimono_inventory','kimono_id','KIMONO','kimonos'),('belt_inventory','belt_id','BELT','belts')]:
                    for row in conn.execute(text(f'SELECT i.{key} resource_id,i.quantity,t.name FROM {table} i JOIN {target} t ON t.id=i.{key} WHERE store_id=:store ORDER BY i.{key}'),{'store':store}).mappings():
                        states=dict(conn.execute(text(f'''SELECT h.status,sum(i.quantity) FROM hold_items i JOIN resource_holds h ON h.id=i.hold_id
                          WHERE h.store_id=:store AND h.date=:day AND i.kind=:kind AND i.resource_id=:resource AND {ACTIVE} GROUP BY h.status'''),
                          {'store':store,'day':day,'kind':kind,'resource':row['resource_id'],'now':now}).all())
                        eligible=usable_quantity(conn,kind,row['resource_id'],store,day,row['quantity'])
                        output.append({**row,'storeId':store,'kind':kind,'held':states.get('HELD',0),'paymentPending':states.get('PAYMENT_PENDING',0),
                          'reserved':states.get('CONFIRMED',0),'unavailable':row['quantity']-eligible,'remaining':max(0,eligible-resources.get((kind,row['resource_id']),0))})
            return response(output)

    @app.post('/api/admin/inventory')
    def create_inventory(body: InventoryCreate,request: Request,actor: STAFF):
        scope(actor,body.storeId,admin=True)
        if bool(body.kimonoId)==bool(body.beltId): fail('請指定一個和服或腰帶商品。',422)
        kind='KIMONO' if body.kimonoId else 'BELT';table='kimono_inventory' if body.kimonoId else 'belt_inventory'
        key='kimono_id' if body.kimonoId else 'belt_id';catalog='kimonos' if body.kimonoId else 'belts';resource=body.kimonoId or body.beltId
        with request.app.state.engine.begin() as conn:
            lock(conn,'catalog')
            if not conn.execute(text(f'SELECT 1 FROM {catalog} WHERE id=:id'),{'id':resource}).first(): fail('查無商品。',422)
            if conn.execute(text('SELECT 1 FROM inventory_units WHERE id=:id'),{'id':body.name}).first(): fail('庫存編號已存在。')
            conn.execute(text('INSERT INTO inventory_units(id,store_id,kind,resource_id) VALUES (:id,:store,:kind,:resource)'),{'id':body.name,'store':body.storeId,'kind':kind,'resource':resource})
            conn.execute(text(f'''INSERT INTO {table}(store_id,{key},quantity) VALUES (:store,:resource,1)
              ON CONFLICT(store_id,{key}) DO UPDATE SET quantity={table}.quantity+1'''),{'store':body.storeId,'resource':resource})
            audit(conn,actor['uid'],body.storeId,'INVENTORY_CREATE',body.name,request.app.state.clock())
            return response({'inventoryId':body.name,'status':'AVAILABLE'})

    @app.post('/api/admin/bookings/{number}/rentals')
    def rent(number: str,body: RentalInput,request: Request,actor: STAFF):
        with request.app.state.engine.begin() as conn:
            row=locked_booking(conn,number);scope(actor,row['snapshot']['storeId'])
            prior=conn.execute(text('SELECT * FROM rental_records WHERE booking_no=:id'),{'id':number}).mappings().first()
            if prior:
                if set(prior['unit_ids'])!=set(body.inventoryIds): fail('已出借的庫存清單不同。')
                return response({'rentalId':prior['id'],'status':'RETURNED' if prior['returned_at'] else 'RENTED'})
            if row['status']!='REDEEMED': fail('核銷完成後才能出借。')
            now=request.app.state.clock()
            try: handed=datetime.fromisoformat(body.handedAt) if body.handedAt else now
            except ValueError: fail('實際交付時間格式不正確。',422)
            if handed.tzinfo is None or handed>now: fail('實際交付時間必須含時區，且不得晚於現在。',422)
            if body.handedAt and not body.reason.strip(): fail('補登出借必須填寫原因。',422)
            if handed.astimezone(JAPAN).date()!=date.fromisoformat(row['snapshot']['date']): fail('交付時間必須在原預約日期；跨日補登請填寫當時實際時間。')
            units=list(conn.execute(text('SELECT unit_id FROM unit_allocations WHERE booking_no=:id AND NOT released'),{'id':number}).scalars())
            if len(set(body.inventoryIds))!=len(body.inventoryIds) or set(units)!=set(body.inventoryIds): fail('交付庫存必須與此預約分配的全部商品一致。')
            actual=conn.execute(text("SELECT id FROM inventory_units WHERE id=ANY(:ids) AND status='AVAILABLE' FOR UPDATE"),{'ids':units}).all()
            if len(actual)!=len(units): fail('所選庫存尚未完成整備。')
            identifier='RL'+secrets.token_hex(10).upper()
            conn.execute(text('INSERT INTO rental_records VALUES (:id,:booking,:actor,:units,:now,NULL,NULL)'),{'id':identifier,'booking':number,'actor':actor['uid'],'units':units,'now':handed})
            conn.execute(text("UPDATE inventory_units SET status='RENTED' WHERE id=ANY(:ids)"),{'ids':units})
            conn.execute(text("UPDATE bookings SET status='RENTED' WHERE booking_no=:id"),{'id':number})
            audit(conn,actor['uid'],row['snapshot']['storeId'],'RENTAL_START',number,now,inventoryIds=units,handedAt=handed.isoformat(),reason=body.reason,correction=body.handedAt is not None)
            return response({'rentalId':identifier,'status':'RENTED'})

    @app.post('/api/admin/bookings/{number}/close-unserved')
    def close_unserved(number: str,body: ServiceCloseInput,request: Request,actor: STAFF):
        if not body.noItemsHanded or not body.reason.strip(): fail('請確認未交付任何商品，並填寫結束原因。',422)
        with request.app.state.engine.begin() as conn:
            row=locked_booking(conn,number);scope(actor,row['snapshot']['storeId']);now=request.app.state.clock()
            if conn.execute(text("SELECT 1 FROM operation_audits WHERE action='SERVICE_CLOSED' AND target_id=:id"),{'id':number}).first():
                return response({'status':'SERVICE_ENDED','message':'此筆已確認未交付結案。'})
            if row['status'] not in ('CHECKED_IN','REDEEMED'): fail('僅限已到場、尚未出借的預約。')
            if conn.execute(text('SELECT 1 FROM rental_records WHERE booking_no=:id'),{'id':number}).first(): fail('已有出借紀錄，請依實際商品逐件登記歸還。')
            conn.execute(text("UPDATE bookings SET status='COMPLETED' WHERE booking_no=:id"),{'id':number})
            conn.execute(text("UPDATE resource_holds SET status='RELEASED' WHERE id=:id"),{'id':row['hold_id']})
            conn.execute(text('UPDATE unit_allocations SET released=true WHERE booking_no=:id'),{'id':number})
            conn.execute(text('UPDATE booking_tickets SET token_hash=NULL,expires_at=NULL WHERE booking_no=:id'),{'id':number})
            audit(conn,actor['uid'],row['snapshot']['storeId'],'SERVICE_CLOSED',number,now,reason=body.reason,noItemsHanded=True)
            return response({'status':'SERVICE_ENDED','message':'已記錄到場未服務並解除占用；商品實物狀態與付款維持原紀錄。'})

    @app.post('/api/admin/inventory-transfers')
    def transfer(body: TransferInput,request: Request,actor: STAFF):
        with request.app.state.engine.begin() as conn:
            conn.execute(text('LOCK TABLE inventory_units IN EXCLUSIVE MODE'))
            unit=conn.execute(text('SELECT * FROM inventory_units WHERE id=:id FOR UPDATE'),{'id':body.inventoryId}).mappings().first()
            if not unit: fail('查無庫存。',404)
            scope(actor,unit['store_id'],admin=True);scope(actor,body.toStoreId,admin=True)
            if unit['store_id']==body.toStoreId or unit['status']!='AVAILABLE': fail('只能調撥已整備的商品至另一門市。')
            pending=conn.execute(text('''SELECT 1 FROM resource_holds h JOIN hold_items i ON i.hold_id=h.id
              WHERE h.store_id=:store AND i.kind=:kind AND i.resource_id=:resource AND h.date>=:day
              AND (h.status IN ('CONFIRMED','PAYMENT_PENDING') OR (h.status='HELD' AND h.expires_at>:now)) LIMIT 1'''),
              {'store':unit['store_id'],'kind':unit['kind'],'resource':unit['resource_id'],'day':request.app.state.clock().date(),'now':request.app.state.clock()}).first()
            if pending: fail('商品仍有未完成預約或保留，不能跨店調撥。')
            table,key=('kimono_inventory','kimono_id') if unit['kind']=='KIMONO' else ('belt_inventory','belt_id')
            conn.execute(text(f'UPDATE {table} SET quantity=quantity-1 WHERE store_id=:store AND {key}=:resource'),{'store':unit['store_id'],'resource':unit['resource_id']})
            conn.execute(text(f'''INSERT INTO {table}(store_id,{key},quantity) VALUES (:store,:resource,1)
              ON CONFLICT(store_id,{key}) DO UPDATE SET quantity={table}.quantity+1'''),{'store':body.toStoreId,'resource':unit['resource_id']})
            conn.execute(text('UPDATE inventory_units SET store_id=:store WHERE id=:id'),{'id':unit['id'],'store':body.toStoreId})
            audit(conn,actor['uid'],unit['store_id'],'INVENTORY_TRANSFER',unit['id'],request.app.state.clock(),toStoreId=body.toStoreId,reason=body.reason)
            return response({'status':'TRANSFERRED'})

    @app.post('/api/admin/rentals/{identifier}/return')
    def returned(identifier: str,body: ReturnInput,request: Request,actor: STAFF):
        if not body.returned: fail('請確認商品已歸還或已逐件核對異常。',422)
        if body.inventoryIds is None: fail('請重新載入頁面，逐件指定本次歸還或異常處理的商品；不能直接全數歸還。',422)
        with request.app.state.engine.begin() as conn:
            rental=conn.execute(text('SELECT * FROM rental_records WHERE id=:id'),{'id':identifier}).mappings().first()
            if not rental: fail('查無租借紀錄。',404)
            row=locked_booking(conn,rental['booking_no']);scope(actor,row['snapshot']['storeId'])
            rental=conn.execute(text('SELECT * FROM rental_records WHERE id=:id FOR UPDATE'),{'id':identifier}).mappings().one()
            selected=body.inventoryIds
            if len(set(selected))!=len(selected) or not set(selected)<=set(rental['unit_ids']): fail('歸還商品必須屬於此筆出借，且不可重複。',422)
            if body.condition!='CLEANING' and not body.reason.strip(): fail('維修或停用／遺失必須填寫原因。',422)
            done=returned_units(conn,rental)
            fresh=[unit for unit in selected if unit not in done]
            now=request.app.state.clock();impacts=[]
            for unit in sorted(fresh):
                current=conn.execute(text('SELECT status FROM inventory_units WHERE id=:id FOR UPDATE'),{'id':unit}).scalar_one()
                if current!='RENTED': fail('商品實物狀態與出借紀錄不符，請先查核。')
                conn.execute(text('UPDATE inventory_units SET status=:status WHERE id=:id'),{'id':unit,'status':body.condition})
                audit(conn,actor['uid'],row['snapshot']['storeId'],'RENTAL_UNIT_RETURN',identifier,now,inventoryId=unit,condition=body.condition,reason=body.reason,bookingNo=row['booking_no'])
                audit(conn,actor['uid'],row['snapshot']['storeId'],'INVENTORY_STATE',unit,now,old=current,new=body.condition,reason=body.reason or '門市確認歸還，待檢查與清潔',rentalId=identifier)
                impacts.extend(future_impacts(conn,unit,now))
            remaining=[unit for unit in rental['unit_ids'] if unit not in done and unit not in fresh]
            if not remaining and not rental['returned_at']:
                conn.execute(text('UPDATE rental_records SET returned_at=:now,returned_by=:actor WHERE id=:id'),{'id':identifier,'now':now,'actor':actor['uid']})
                conn.execute(text("UPDATE bookings SET status='RETURNED' WHERE booking_no=:id"),{'id':row['booking_no']})
                audit(conn,actor['uid'],row['snapshot']['storeId'],'RENTAL_RETURN',row['booking_no'],now)
            return response({'status':'PARTIALLY_RETURNED' if remaining else 'RETURNED','outstandingInventoryIds':remaining,'affectedBookings':impacts,
                'message':('已記錄所選商品；其餘商品仍未歸還。' if remaining else '已記錄全部商品；完成檢查與整備後才可出租。')+(' 有後續預約，請確認換件或聯絡客人。' if impacts else '')})

    @app.get('/api/admin/slots')
    def slots(request: Request,actor: STAFF,date: str|None=None):
        day=query_day(date,request.app.state.clock())
        with request.app.state.engine.connect() as conn:
            rows=conn.execute(text('SELECT * FROM slots WHERE store_id=ANY(:stores) AND date=:day ORDER BY store_id,start_time'),{'stores':[g['store_id'] for g in actor['grants']],'day':day}).mappings().all()
            result=[]
            for row in rows:
                _,used=usage(conn,row['store_id'],day,request.app.state.clock())
                photo=photography_usage(conn,row['store_id'],day,request.app.state.clock())
                result.append({**row,'slotId':row['id'],'name':row['start_time'].strftime('%H:%M'),'status':'OPEN' if row['is_active'] else 'CLOSED','remaining':max(0,row['capacity']-used.get(row['id'],0)),
                  'photographyRemaining':max(0,row['photography_capacity']-photo.get(row['id'],0))})
            return response(result)

    @app.patch('/api/admin/slots/{identifier}')
    def patch_slot(identifier: str,body: SlotPatch,request: Request,actor: STAFF):
        with request.app.state.engine.begin() as conn:
            row=conn.execute(text('SELECT * FROM slots WHERE id=:id'),{'id':identifier}).mappings().first()
            if not row: fail('查無場次。',404)
            scope(actor,row['store_id']);lock(conn,'day:'+row['store_id']+':'+row['date'].isoformat())
            _,used=usage(conn,row['store_id'],row['date'],request.app.state.clock())
            photo_used=photography_usage(conn,row['store_id'],row['date'],request.app.state.clock())
            if body.capacity is not None and body.capacity<used.get(identifier,0) or body.isActive is False and used.get(identifier,0)>0: fail('不能縮減或關閉已有保留的場次。')
            if body.photographyCapacity is not None and body.photographyCapacity<photo_used.get(identifier,0): fail('不能縮減已有保留的攝影名額。')
            fields={k:v for k,v in [('capacity',body.capacity),('photography_capacity',body.photographyCapacity),('is_active',body.isActive)] if v is not None}
            if not fields: fail('沒有可更新的欄位。',422)
            conn.execute(text('UPDATE slots SET '+','.join(k+'=:'+k for k in fields)+' WHERE id=:id'),{'id':identifier,**fields})
            audit(conn,actor['uid'],row['store_id'],'SLOT_UPDATE',identifier,request.app.state.clock(),changes=fields)
            return response({'status':'UPDATED'})
