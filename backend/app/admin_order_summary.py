"""Staff-only presentation data. No payment or fulfilment writes."""
from datetime import datetime
from sqlalchemy import text


def booking_names(conn, numbers, stores):
    if not numbers or not stores:
        return {}
    rows = conn.execute(text("""SELECT b.booking_no,q.snapshot->'draft'->>'name' name
      FROM bookings b JOIN payment_orders p ON p.order_no=b.order_no
      JOIN pricing_quotes q ON q.id=p.quote_id
      WHERE b.booking_no=ANY(:numbers) AND b.snapshot->>'storeId'=ANY(:stores)"""),
      {'numbers':list(numbers),'stores':list(stores)}).mappings()
    return {r['booking_no']:{'name':r['name'] or ''} for r in rows}


def order_metadata(conn, numbers, stores, now):
    if not numbers or not stores:
        return {}
    from app.lifecycle import booking_result
    from app.main import JAPAN
    rows = list(conn.execute(text("""SELECT p.order_no,q.snapshot quote_snapshot,
      h.date,sl.start_time,h.store_id,s.name store_name,b.booking_no
      FROM payment_orders p JOIN pricing_quotes q ON q.id=p.quote_id
      JOIN resource_holds h ON h.id=p.hold_id JOIN slots sl ON sl.id=h.slot_id
      JOIN stores s ON s.id=h.store_id LEFT JOIN bookings b ON b.order_no=p.order_no
      WHERE p.order_no=ANY(:numbers) AND h.store_id=ANY(:stores)"""),
      {'numbers':list(numbers),'stores':list(stores)}).mappings())
    bookings = {r['order_no']:r for r in conn.execute(text("""SELECT * FROM bookings
      WHERE order_no=ANY(:numbers) AND snapshot->>'storeId'=ANY(:stores)"""),
      {'numbers':list(numbers),'stores':list(stores)}).mappings()}
    pending_people = [p for r in rows if r['order_no'] not in bookings
                      for p in r['quote_snapshot'].get('draft',{}).get('participants',[])]
    kimono_ids = list({p['kimonoId'] for p in pending_people if p.get('kimonoId')})
    belt_ids = list({p['beltId'] for p in pending_people if p.get('beltId')})
    kimonos = dict(conn.execute(text('SELECT id,name FROM kimonos WHERE id=ANY(:ids)'),{'ids':kimono_ids}).all()) if kimono_ids else {}
    belts = dict(conn.execute(text('SELECT id,name FROM belts WHERE id=ANY(:ids)'),{'ids':belt_ids}).all()) if belt_ids else {}
    result = {}
    for row in rows:
        draft = row['quote_snapshot'].get('draft',{})
        if row['order_no'] in bookings:
            value = booking_result(conn,bookings[row['order_no']],now)
            value['bookingStatus'] = value['status']
        else:
            value = {'bookingStatus':'PAYMENT_PENDING','date':str(row['date']),
                     'startTime':datetime.combine(row['date'],row['start_time'],tzinfo=JAPAN).isoformat(),
                     'storeId':row['store_id'],'storeName':row['store_name'],
                     'guests':[{'role':p['role'],'kimonoName':kimonos.get(p.get('kimonoId'),'商品名稱待查核'),
                                'beltName':belts.get(p.get('beltId'))} for p in draft.get('participants',[])]}
        # List views need the contact name; full contact remains in the scoped detail endpoint.
        value['contact'] = {'name':draft.get('name') or ''}
        result[row['order_no']] = value
    return result
