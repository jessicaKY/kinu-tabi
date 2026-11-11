"""Physical state is changed only by explicit, scoped store operations.

Per-unit returns are durable audit events, serialized by the rental/booking locks.
Legacy fully returned rentals continue to use returned_at as a fallback.
"""
from datetime import datetime
from zoneinfo import ZoneInfo
from sqlalchemy import text

JAPAN = ZoneInfo('Asia/Tokyo')

def returned_units(conn, rental):
    events = conn.execute(text("SELECT details,created_at FROM operation_audits WHERE action='RENTAL_UNIT_RETURN' AND target_id=:id ORDER BY created_at"), {'id':rental['id']}).mappings()
    result = {e['details']['inventoryId']:e['created_at'] for e in events}
    if rental['returned_at']:
        for unit in rental['unit_ids']: result.setdefault(unit, rental['returned_at'])
    return result

def outstanding_units(conn, rental):
    done = returned_units(conn, rental)
    return [unit for unit in rental['unit_ids'] if unit not in done]

def active_rental(conn, unit):
    rows = conn.execute(text('SELECT * FROM rental_records WHERE :unit=ANY(unit_ids) AND returned_at IS NULL'), {'unit':unit}).mappings()
    return any(unit in outstanding_units(conn, r) for r in rows)

def future_impacts(conn, unit, now):
    return [dict(r) for r in conn.execute(text("""SELECT a.booking_no,a.date,b.status FROM unit_allocations a JOIN bookings b ON b.booking_no=a.booking_no
        WHERE a.unit_id=:unit AND NOT a.released AND a.date>=:day
        AND b.status IN ('CONFIRMED','CHECKED_IN','REDEEMED') ORDER BY a.date,a.booking_no"""), {'unit':unit,'day':now.astimezone(JAPAN).date()}).mappings()]

def fulfillment(conn, row, now):
    from app.lifecycle import booking_day_end
    rental = conn.execute(text('SELECT * FROM rental_records WHERE booking_no=:id'), {'id':row['booking_no']}).mappings().first()
    closed = conn.execute(text("SELECT details FROM operation_audits WHERE action='SERVICE_CLOSED' AND target_id=:id ORDER BY created_at DESC LIMIT 1"), {'id':row['booking_no']}).scalar_one_or_none()
    overdue = now >= booking_day_end(row)
    if closed: return {'fulfillmentStatus':'SERVICE_ENDED','serviceEndReason':closed.get('reason'),'outstandingInventoryIds':[]}
    if rental:
        remaining = outstanding_units(conn,rental)
        status = 'OVERDUE' if remaining and overdue else 'PARTIALLY_RETURNED' if remaining and len(remaining)<len(rental['unit_ids']) else 'RENTED' if remaining else 'RETURNED'
        return {'fulfillmentStatus':status,'outstandingInventoryIds':remaining,'returnedInventoryIds':list(returned_units(conn,rental))}
    status = 'HANDOVER_REVIEW' if row['status']=='REDEEMED' and overdue else 'AWAITING_HANDOVER' if row['status']=='REDEEMED' else 'ATTENDED_UNFINISHED' if row['status']=='CHECKED_IN' and overdue else row['status']
    return {'fulfillmentStatus':status,'outstandingInventoryIds':[]}
