"""Read-only stock reconciliation; audit-only checks/actions never free stock.

Daily snapshots use current physical truth, not a reconstruction of a past day.
The existing lifecycle worker runs this after no-show release every 30 seconds.
"""
from datetime import timedelta, date
from hashlib import sha256
import json
from sqlalchemy import text
from app.rental_state import JAPAN, outstanding_units
from app.booking import ACTIVE


def summarize(baselines, units, promises, outstanding, assignments):
    result=[]
    for base in baselines:
        kind, resource=base['kind'],base['resource_id']
        stock=[u for u in units if (u['kind'],u['resource_id'])==(kind,resource)]
        blocked=[{'inventoryId':u['id'],'status':'RENTED' if u['id'] in outstanding else u['status']} for u in stock if u['status']!='AVAILABLE' or u['id'] in outstanding]
        available=sum(u['status']=='AVAILABLE' and u['id'] not in outstanding for u in stock)
        demand=[p for p in promises if (p['kind'],p['resource_id'])==(kind,resource)]
        confirmed=sum(p['quantity'] for p in demand if p.get('booking_no'))
        pending=sum(p['quantity'] for p in demand if not p.get('booking_no'))
        blocked_ids={u['inventoryId'] for u in blocked}
        affected=sorted({a['booking_no'] for a in assignments if a['unit_id'] in blocked_ids})
        baseline=int(base['quantity'])
        # Extra unregistered pieces must not silently expand promised capacity.
        serviceable=min(baseline,available)
        missing=max(0,baseline-len(stock))
        shortage=max(0,confirmed-serviceable)
        hold_shortage=max(0,confirmed+pending-serviceable)
        if blocked or missing or len(stock)!=baseline or shortage or hold_shortage or affected:
            result.append({'kind':kind,'resourceId':resource,'name':base['name'],'baseline':baseline,
              'physicalCount':len(stock),'serviceable':serviceable,'blocked':blocked,'missing':missing,
              'confirmedDemand':confirmed,'pendingDemand':pending,'shortage':shortage,'holdShortage':hold_shortage,
              'affectedBookings':affected,'bookingNos':sorted({p['booking_no'] for p in demand if p.get('booking_no')})})
    return result


def report(conn,store,day,now):
    baselines=list(conn.execute(text("""SELECT i.kimono_id resource_id,'KIMONO' kind,i.quantity,k.name FROM kimono_inventory i JOIN kimonos k ON k.id=i.kimono_id WHERE i.store_id=:store AND k.is_active
      UNION ALL SELECT i.belt_id,'BELT',i.quantity,b.name FROM belt_inventory i JOIN belts b ON b.id=i.belt_id WHERE i.store_id=:store AND b.is_active"""),{'store':store}).mappings())
    units=list(conn.execute(text("SELECT * FROM inventory_units WHERE store_id=:store AND id NOT LIKE 'TEST-%' ORDER BY id"),{'store':store}).mappings())
    outstanding=set()
    for rental in conn.execute(text("SELECT r.* FROM rental_records r JOIN bookings b ON b.booking_no=r.booking_no WHERE b.snapshot->>'storeId'=:store AND r.returned_at IS NULL"),{'store':store}).mappings():
        outstanding.update(outstanding_units(conn,rental))
    promises=list(conn.execute(text(f"""SELECT i.kind,i.resource_id,i.quantity,b.booking_no FROM resource_holds h
      JOIN hold_items i ON i.hold_id=h.id LEFT JOIN bookings b ON b.hold_id=h.id
      WHERE h.store_id=:store AND h.date=:day AND {ACTIVE}
      AND (b.booking_no IS NULL OR (b.booking_no NOT LIKE 'KBTEST%' AND b.status IN ('CONFIRMED','CHECKED_IN','REDEEMED')
        AND NOT EXISTS(SELECT 1 FROM operation_audits a WHERE a.action='SERVICE_CLOSED' AND a.target_id=b.booking_no)
        AND NOT EXISTS(SELECT 1 FROM rental_records r WHERE r.booking_no=b.booking_no)))"""),{'store':store,'day':day,'now':now}).mappings())
    assignments=list(conn.execute(text("""SELECT a.unit_id,a.booking_no FROM unit_allocations a JOIN bookings b ON b.booking_no=a.booking_no
      WHERE a.date=:day AND NOT a.released AND b.snapshot->>'storeId'=:store
      AND b.status IN ('CONFIRMED','CHECKED_IN','REDEEMED') AND b.booking_no NOT LIKE 'KBTEST%'
      AND NOT EXISTS(SELECT 1 FROM rental_records r WHERE r.booking_no=b.booking_no)
      AND NOT EXISTS(SELECT 1 FROM operation_audits e WHERE e.action='SERVICE_CLOSED' AND e.target_id=b.booking_no)"""),{'store':store,'day':day}).mappings())
    alerts=summarize(baselines,units,promises,outstanding,assignments)
    numbers=sorted({n for a in alerts for n in a['bookingNos']+a['affectedBookings']})
    summaries={}
    if numbers:
        rows=conn.execute(text("""SELECT b.booking_no,b.snapshot->>'startTime' start_time,
          q.snapshot->'draft'->>'name' name FROM bookings b
          JOIN payment_orders p ON p.order_no=b.order_no JOIN pricing_quotes q ON q.id=p.quote_id
          WHERE b.booking_no=ANY(:numbers) AND b.snapshot->>'storeId'=:store
          AND b.snapshot->>'date'=:day"""),{'numbers':numbers,'store':store,'day':str(day)}).mappings()
        summaries={r['booking_no']:{'bookingNo':r['booking_no'],'name':r['name'] or '',
                   'startTime':r['start_time'],'date':str(day)} for r in rows}
    for alert in alerts:
        alert['bookings']=[{**summaries[n],'assignedUnavailable':n in alert['affectedBookings']}
                           for n in sorted(set(alert['bookingNos']+alert['affectedBookings'])) if n in summaries]
    return {'storeId':store,'date':str(day),'asOf':now.isoformat(),'alerts':alerts}


def target(store,day):return 'inventory-check:'+store+':'+str(day)


def record_check(conn,store,day,now,actor='SYSTEM',reason='AUTOMATIC'):
    from app.lifecycle import audit
    from app.booking import lock
    key=target(store,day);lock(conn,key)
    data=report(conn,store,day,now)
    fingerprint=sha256(json.dumps(data['alerts'],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    prev=conn.execute(text("SELECT details FROM operation_audits WHERE action='INVENTORY_CHECK' AND target_id=:id ORDER BY created_at DESC,id DESC LIMIT 1"),{'id':key}).scalar_one_or_none()
    # Once per Japanese day even if unchanged. Differences persist immediately.
    if reason!='AUTOMATIC' or not prev or prev.get('fingerprint')!=fingerprint or prev.get('checkedOn')!=str(now.astimezone(JAPAN).date()):
        audit(conn,actor,store,'INVENTORY_CHECK',key,now,**data,fingerprint=fingerprint,checkedOn=str(now.astimezone(JAPAN).date()),reason=reason)
    return data


def history(conn,store,day):
    return [dict(r) for r in conn.execute(text("""SELECT actor_uid,action,details,created_at FROM operation_audits
      WHERE store_id=:store AND target_id=:target AND action IN ('INVENTORY_CHECK','INVENTORY_CHECK_ACTION')
      ORDER BY created_at DESC,id DESC LIMIT 30"""),{'store':store,'target':target(store,day)}).mappings()]


def sweep_inventory(engine,now):
    today=now.astimezone(JAPAN).date()
    with engine.connect() as conn:
        stores=list(conn.execute(text('SELECT id,closing_time FROM stores')).mappings())
    for store_row in stores:
        store=store_row['id']
        with engine.begin() as conn:
            # Store transaction gives a consistent stock/demand read across queries.
            conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
            dates={today,today+timedelta(days=1)}
            dates.update(conn.execute(text(f"SELECT DISTINCT h.date FROM resource_holds h WHERE h.store_id=:store AND h.date>=:day AND {ACTIVE}"),{'store':store,'day':today,'now':now}).scalars())
            for day in sorted(dates):record_check(conn,store,day,now)
            if now.astimezone(JAPAN).time().replace(tzinfo=None)>=store_row['closing_time']:
                tomorrow=today+timedelta(days=1)
                closed=conn.execute(text("SELECT 1 FROM operation_audits WHERE action='INVENTORY_CHECK' AND target_id=:target AND details->>'reason'='CLOSING_AUTO' AND details->>'checkedOn'=:today LIMIT 1"),{'target':target(store,tomorrow),'today':str(today)}).first()
                if not closed:record_check(conn,store,tomorrow,now,reason='CLOSING_AUTO')


def install_routes(app):
    from typing import Annotated, Literal
    from fastapi import Depends, Request
    from pydantic import Field
    from app.booking import Model, Id, fail
    from app.lifecycle import staff,scope,audit
    from app.main import response
    STAFF=Annotated[dict,Depends(staff)]
    class CheckInput(Model):
        storeId: Id
        date: Annotated[str,Field(min_length=10,max_length=10)]
    class ActionInput(CheckInput):
        kind: Literal['KIMONO','BELT']
        resourceId: Id
        action: Literal['PHYSICAL_CHECKED','REPLACEMENT_ARRANGED','CUSTOMER_CONTACTED']
        note: Annotated[str,Field(min_length=1,max_length=500)]
        bookingNo: Id | None = None
    def checked_day(value,now):
        try:day=date.fromisoformat(value)
        except ValueError:fail('日期格式無效。',422)
        if day<now.astimezone(JAPAN).date():fail('此檢查依目前實物狀態評估，請選今天或未來日期。',422)
        return day
    @app.get('/api/admin/inventory-checks')
    def get_checks(request:Request,actor:STAFF,storeId:str,date:str):
        scope(actor,storeId);now=request.app.state.clock();day=checked_day(date,now)
        with request.app.state.engine.begin() as conn:
            conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
            return response({**report(conn,storeId,day,now),'history':history(conn,storeId,day)})
    @app.post('/api/admin/inventory-checks')
    def close_check(body:CheckInput,request:Request,actor:STAFF):
        scope(actor,body.storeId);now=request.app.state.clock();day=checked_day(body.date,now)
        with request.app.state.engine.begin() as conn:
            conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
            return response(record_check(conn,body.storeId,day,now,actor['uid'],'STORE_CLOSE'))
    @app.post('/api/admin/inventory-checks/actions')
    def check_action(body:ActionInput,request:Request,actor:STAFF):
        scope(actor,body.storeId);now=request.app.state.clock();day=checked_day(body.date,now)
        if not body.note.strip():fail('請填寫實際處理內容。',422)
        with request.app.state.engine.begin() as conn:
            data=report(conn,body.storeId,day,now)
            alert=next((a for a in data['alerts'] if a['kind']==body.kind and a['resourceId']==body.resourceId),None)
            if not alert:fail('此項差異已改變，請重新檢查。',409)
            if body.action=='CUSTOMER_CONTACTED' and not body.bookingNo:fail('請選擇已聯絡的預約。',422)
            if body.bookingNo and body.bookingNo not in {b['bookingNo'] for b in alert['bookings']}:
                fail('此預約不在本次門市、日期與商品的核對清單內，請重新檢查。',409)
            audit(conn,actor['uid'],body.storeId,'INVENTORY_CHECK_ACTION',target(body.storeId,day),now,
                kind=body.kind,resourceId=body.resourceId,handlingAction=body.action,note=body.note.strip(),bookingNo=body.bookingNo)
        return response({'recorded':True,'message':'已記錄處理進度；庫存狀態及預約分配未變更。'})
