"""Maintain the existing assignment catalog; order snapshots are never rewritten."""
from datetime import datetime
from typing import Annotated
from fastapi import Depends,Request
from pydantic import Field,StrictBool
from sqlalchemy import text
from app.booking import Model,Id,fail,lock
from app.lifecycle import staff,audit,scope

TABLES={'plans':'plans','kimonos':'kimonos','accessories':'belts','photography-options':'photography_options','stores':'stores'}


class CatalogPatch(Model):
    name: Annotated[str,Field(min_length=1,max_length=100)] | None=None
    description: Annotated[str,Field(max_length=5000)] | None=None
    priceTwd: Annotated[int,Field(ge=0,le=20000000)] | None=None
    photographyRefundAmount: Annotated[int,Field(ge=0,le=20000000)] | None=None
    isActive: StrictBool | None=None


class SlotCreate(Model):
    name: Id
    storeId: Id
    startTime: Annotated[str,Field(min_length=10,max_length=40)]
    capacity: Annotated[int,Field(ge=1,le=100)]
    photographyCapacity: Annotated[int,Field(ge=0,le=100)] | None=None


def install(app):
    from app.main import response
    STAFF=Annotated[dict,Depends(staff)]

    @app.get('/api/admin/catalog/{category}')
    def listing(category: str,request: Request,actor: STAFF):
        if category not in TABLES: fail('查無目錄。',404)
        table=TABLES[category]
        if table!='stores' and not any(g['role']=='ADMIN' for g in actor['grants']): fail('此項商品維護僅限總管理員。',403)
        with request.app.state.engine.connect() as conn:
            if table=='stores':
                rows=conn.execute(text('SELECT * FROM stores WHERE id=ANY(:stores) ORDER BY id'),{'stores':[g['store_id'] for g in actor['grants']]}).mappings().all()
            else: rows=conn.execute(text(f'SELECT * FROM {table} ORDER BY id')).mappings().all()
            return response([dict(r) for r in rows])

    @app.patch('/api/admin/catalog/{category}/{identifier}')
    def patch(category: str,identifier: str,body: CatalogPatch,request: Request,actor: STAFF):
        if category not in TABLES: fail('查無目錄。',404)
        table=TABLES[category]
        if table=='stores': scope(actor,identifier,admin=True)
        elif not any(g['role']=='ADMIN' for g in actor['grants']): fail('只有總管理員可變更商品或價格。',403)
        mapping={'name':'name','description':'description','priceTwd':'price_twd','photographyRefundAmount':'photography_refund_amount','isActive':'is_active'}
        fields={mapping[k]:v for k,v in body.model_dump(exclude_none=True).items()}
        allowed={'name','is_active'}|({'price_twd'} if table in ('plans','belts','photography_options') else set())|({'description'} if table in ('plans','photography_options') else set())|({'photography_refund_amount'} if table=='plans' else set())
        if not fields or set(fields)-allowed: fail('此類型不支援指定欄位。',422)
        with request.app.state.engine.begin() as conn:
            # SHARE locks in quote validation serialize with this catalog write.
            conn.execute(text(f'LOCK TABLE {table} IN ROW EXCLUSIVE MODE'))
            row=conn.execute(text(f'SELECT * FROM {table} WHERE id=:id FOR UPDATE'),{'id':identifier}).mappings().first()
            if not row: fail('查無目錄資料。',404)
            if table=='photography_options' and row['booking_mode']=='ON_SITE_ONLY' and 'price_twd' in fields: fail('棚拍維持現場洽詢，不設定線上價格。',422)
            if table=='plans' and fields.get('photography_refund_amount',row['photography_refund_amount'])>fields.get('price_twd',row['price_twd']): fail('攝影退款拆分不能超過方案總額。',422)
            conn.execute(text(f'UPDATE {table} SET '+','.join(k+'=:'+k for k in fields)+' WHERE id=:id'),{'id':identifier,**fields})
            audit(conn,actor['uid'],identifier if table=='stores' else None,'CATALOG_UPDATE',identifier,request.app.state.clock(),changes=fields)
            return response({'status':'UPDATED','message':'已更新目錄；既有訂單仍保留原成交資料。'})

    @app.post('/api/admin/slots')
    def slot(body: SlotCreate,request: Request,actor: STAFF):
        scope(actor,body.storeId)
        try: starts=datetime.fromisoformat(body.startTime)
        except ValueError: fail('日期時間無效。',422)
        if starts.tzinfo: fail('請輸入門市日本當地日期時間。',422)
        with request.app.state.engine.begin() as conn:
            lock(conn,'day:'+body.storeId+':'+starts.date().isoformat())
            store=conn.execute(text('SELECT * FROM stores WHERE id=:id'),{'id':body.storeId}).mappings().one()
            if not store['opening_time']<=starts.time()<=store['last_dressing_time']: fail('場次不在門市著裝受理時間內。',422)
            if conn.execute(text('SELECT 1 FROM slots WHERE id=:id OR (store_id=:store AND date=:day AND start_time=:time)'),{'id':body.name,'store':body.storeId,'day':starts.date(),'time':starts.time()}).first(): fail('場次編號或時間已存在。')
            conn.execute(text('''INSERT INTO slots(id,store_id,date,start_time,capacity,photography_capacity)
              VALUES (:id,:store,:day,:time,:cap,:photo)'''),{'id':body.name,'store':body.storeId,'day':starts.date(),'time':starts.time(),'cap':body.capacity,'photo':body.photographyCapacity if body.photographyCapacity is not None else body.capacity})
            audit(conn,actor['uid'],body.storeId,'SLOT_CREATE',body.name,request.app.state.clock())
            return response({'slotId':body.name,'status':'CREATED'})
