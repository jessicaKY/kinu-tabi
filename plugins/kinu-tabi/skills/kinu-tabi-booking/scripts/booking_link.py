"""Read confirmed form preferences from stdin; emit a website fragment handoff.

The CLI rechecks public stock before emitting a link. No drafts, holds or payments.
"""
from datetime import date
import json
import re
import sys
from urllib.parse import quote


def booking_link(data):
    def text(key, limit=128):
        value = data.get(key)
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise ValueError('Missing or invalid ' + key)
        return value.strip()

    p = {key: text(key) for key in ('planId', 'storeId', 'date', 'slot')}
    p.update(v=1, city=text('city'), name=text('name', 40), email=text('email', 40), phone=text('phone', 16))
    if p['city'] not in ('tokyo', 'kyoto') or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', p['date']):
        raise ValueError('Use a full date and tokyo or kyoto')
    date.fromisoformat(p['date'])
    from stock_check import schedule_state
    schedule = schedule_state(p['date'], p['slot'], require_time=True)
    if not schedule['ok']:
        raise ValueError(schedule['message'])
    if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', p['email']) or not re.fullmatch(r'\+?[1-9][0-9]{3,14}', p['phone']):
        raise ValueError('A valid contact email and country-code phone are required')
    if type(data.get('photography')) is not bool:
        raise ValueError('Ask whether photography is selected')
    p['photography'] = data['photography']
    people = data.get('participants')
    if not isinstance(people, list) or not 1 <= len(people) <= 3:
        raise ValueError('Ask for 1–3 participants')
    p['participants'] = []
    for i, person in enumerate(people):
        if person.get('role') not in ('FEMALE', 'MALE') or not isinstance(person.get('kimonoId'), str) or not person['kimonoId'].strip():
            raise ValueError('Ask each participant for role and kimono')
        if 'beltId' not in person or (person['beltId'] is not None and (not isinstance(person['beltId'], str) or not person['beltId'].strip())):
            raise ValueError('Ask for a belt or explicit basic belt (null)')
        if person['role'] == 'MALE' and person['beltId'] is not None:
            raise ValueError('Male participants have no belt option')
        p['participants'].append(dict(id='guest_' + str(i + 1), role=person['role'], kimonoId=person['kimonoId'], beltId=person['beltId']))
    raw = json.dumps(p, ensure_ascii=False, separators=(',', ':'))
    if len(raw) > 12000:
        raise ValueError('Handoff is too long')
    return 'https://www.jessicakylin.com/booking#kinu=' + quote(raw, safe='')


if __name__ == '__main__':
    try:
        data = json.load(sys.stdin)
        link = booking_link(data)
        from stock_check import check_stock
        result = check_stock(data['storeId'], data['date'], len(data['participants']), data)
        if result['status'] == 'checked' and result['selectionAvailable']:
            print(link)
        elif result['status'] == 'unknown' and sys.argv[1:] == ['--unverified']:
            print('當日庫存未確認，網站會停在搭配核對步驟。')
            print(link)
        else:
            print(json.dumps(result, ensure_ascii=False))
            sys.exit(2)
    except (ValueError, KeyError, TypeError) as error:
        sys.exit(str(error))
