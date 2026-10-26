"""Twelve calendar months of reception slots; never overwrite staff decisions."""
import calendar
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import text

JAPAN = ZoneInfo('Asia/Tokyo')
# Existing public schedule: 30-minute starts, six reception and six photo places.
INTERVAL_MINUTES = 30
CAPACITY = 6


def booking_window(now):
    today = now.astimezone(JAPAN).date()
    last = today.replace(year=today.year + 1, day=min(today.day, calendar.monthrange(today.year + 1, today.month)[1]))
    return {'from': today.isoformat(), 'through': last.isoformat(), 'months': 12, 'timezone': 'Asia/Tokyo'}


def ensure_schedule(engine, now):
    """Called on startup and once per Japan day. All inserts are idempotent."""
    today = now.astimezone(JAPAN).date()
    through = type(today).fromisoformat(booking_window(now)['through'])
    with engine.begin() as conn:
        # Other API processes may try concurrently; serialize without waiting.
        if not conn.execute(text('SELECT pg_try_advisory_xact_lock(731319012)')).scalar_one():
            return False
        stores = conn.execute(text('SELECT * FROM stores WHERE is_active ORDER BY id')).mappings().all()
        records = []
        for store in stores:
            for offset in range((through - today).days + 1):
                day = today + timedelta(days=offset)
                if day.weekday() in store['weekly_closed_days'] or day in store['special_closures']:
                    continue
                start = datetime.combine(day, store['opening_time'])
                end = datetime.combine(day, store['last_dressing_time'])
                while start <= end:
                    records.append({'id': f"slot-auto-{store['id']}-{day}-{start:%H%M}",
                                    'store': store['id'], 'day': day, 'start': start.time()})
                    start += timedelta(minutes=INTERVAL_MINUTES)
        if records:
            conn.execute(text('''INSERT INTO slots(id,store_id,date,start_time,capacity,photography_capacity,is_active)
              VALUES (:id,:store,:day,:start,6,6,true) ON CONFLICT DO NOTHING'''), records)
    return True
