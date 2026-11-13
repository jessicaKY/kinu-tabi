"""Expire unattended bookings using server time, independent of open browsers."""
from datetime import datetime,timezone,timedelta
import time
from sqlalchemy import text
from app.database import get_engine
from app.lifecycle import locked_booking,audit,notify,booking_day_end


def no_shows(engine,now):
    with engine.connect() as conn:
        ids=list(conn.execute(text("""SELECT booking_no FROM bookings b WHERE status='CONFIRMED'
          AND ((date_trunc('day',(snapshot->>'startTime')::timestamptz AT TIME ZONE 'Asia/Tokyo')+interval '1 day') AT TIME ZONE 'Asia/Tokyo')<=:now
          AND NOT EXISTS(SELECT 1 FROM booking_checkins c WHERE c.booking_no=b.booking_no) LIMIT 100"""),{'now':now}).scalars())
    for identifier in ids:
        with engine.begin() as conn:
            row=locked_booking(conn,identifier)
            if row['status']!='CONFIRMED' or now<booking_day_end(row): continue
            if conn.execute(text('SELECT 1 FROM booking_checkins WHERE booking_no=:id'),{'id':identifier}).first(): continue
            if conn.execute(text('SELECT 1 FROM rental_records WHERE booking_no=:id'),{'id':identifier}).first(): continue
            conn.execute(text("UPDATE bookings SET status='NO_SHOW' WHERE booking_no=:id"),{'id':identifier})
            conn.execute(text("UPDATE resource_holds SET status='RELEASED' WHERE id=:id"),{'id':row['hold_id']})
            conn.execute(text('UPDATE unit_allocations SET released=true WHERE booking_no=:id'),{'id':identifier})
            conn.execute(text('UPDATE booking_tickets SET token_hash=NULL,expires_at=NULL WHERE booking_no=:id'),{'id':identifier})
            audit(conn,'SYSTEM',row['snapshot']['storeId'],'NO_SHOW',identifier,now)


def main():
    engine=get_engine()
    from app.cd_worker_fence import FileFence
    gate = FileFence.from_environment('lifecycle-worker')
    while True:
        with gate.cycle() as allowed:
            if not allowed:
                time.sleep(1)
                continue
            try:
                now=datetime.now(timezone.utc)
                no_shows(engine,now)
                try:
                    from app.inventory_alerts import sweep_inventory
                    sweep_inventory(engine,now)
                except Exception as exc:
                    print('Inventory check deferred: '+type(exc).__name__,flush=True)
                from app.notifications import sweep
                sweep(engine,now)
                from app.retention import expire_backups
                expire_backups(now)
            except Exception as exc: print('Lifecycle check deferred: '+type(exc).__name__,flush=True)
        time.sleep(30)


if __name__=='__main__':main()
