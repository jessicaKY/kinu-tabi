"""Read public KINU TABI catalogs without member credentials; preserve partial results."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import json
import socket
import urllib.error
import urllib.request

ORIGIN = 'https://www.jessicakylin.com'
KINDS = ('stores', 'plans', 'kimonos', 'belts')
PAGES = {'stores': '/stores', 'plans': '/plans', 'kimonos': '/try-on', 'belts': '/try-on'}


def display_choice(row, number):
    previews = row.get('outfitPreviews') or []
    image = row.get('outfitPreviewUrl') or next((p.get('imageUrl') for p in previews if p.get('beltId') is None and p.get('imageUrl')), None) or row.get('imageUrl')
    # Keep only actual first-party image references; never invent fallback assets.
    if isinstance(image, str) and image.startswith('/assets/'):
        image = ORIGIN + image
    elif not isinstance(image, str) or not image.startswith(ORIGIN + '/assets/'):
        image = None
    return {'number': number, 'name': row['name'], 'color': row.get('color'),
            'description': row.get('description'), 'gender': row.get('gender'),
            'imageUrl': image, 'priceTwd': row.get('priceTwd'),
            'isDemo': row.get('isDemo', False)}


def read_catalog(kind, city=None):
    url = ORIGIN + '/api/' + kind
    try:
        request = urllib.request.Request(url, headers={'Accept': 'application/json'})
        with urllib.request.urlopen(request, timeout=15) as response:
            if response.url != url:
                raise ValueError('Unexpected redirect; use the official selection page')
            payload = json.load(response)
        rows = payload.get('data') if isinstance(payload, dict) else payload
        if not isinstance(rows, list) or any(not isinstance(row, dict) or not row.get('id') or not row.get('name') for row in rows):
            raise ValueError('Invalid catalog response')
        rows = [row for row in rows if row.get('isActive', True)]
        if city:
            rows = [row for row in rows if
                    (not row.get('city') or row['city'] == city) and
                    (not row.get('cities') or city in row['cities'])]
        return {'kind': kind, 'ok': True, 'customerPageUrl': ORIGIN + PAGES[kind],
                'displayChoices': [display_choice(row, i + 1) for i, row in enumerate(rows)],
                'items': rows, 'availabilityVerified': False}
    except urllib.error.HTTPError as error:
        category = 'http_' + str(error.code)
    except urllib.error.URLError as error:
        category = 'dns' if isinstance(error.reason, socket.gaierror) else 'network'
    except (TimeoutError, socket.timeout):
        category = 'timeout'
    except (ValueError, TypeError):
        category = 'invalid_response'
    except OSError:
        category = 'network'
    return {'kind': kind, 'ok': False, 'customerPageUrl': ORIGIN + PAGES[kind], 'errorKind': category,
            'nextStep': 'Use platform-permitted network access or the official selection page; preserve other selections.'}


def welcome_message(results):
    """Render the entire current catalog, with no prior-trip or city defaults."""
    def text(value):
        return str(value or '').replace('\n', ' ').replace('|', '\\|').strip()
    stores = results['stores']
    plans = results['plans']
    lines = ['歡迎來到 KINU TABI！目前可以選擇：', '', '**體驗地點**']
    if stores['ok']:
        lines += ['- ' + text(row['name']) for row in sorted(stores['items'], key=lambda row: {'tokyo':0,'kyoto':1}.get(row.get('city'),2))]
        if not stores['items']:
            lines.append('目前沒有啟用中的門市，請稍後再確認。')
    else:
        lines.append('門市清單暫時無法完整取得，可先[查看門市](https://www.jessicakylin.com/stores)，我會協助你接續選擇。')
    lines += ['', '**和服方案**']
    if plans['ok']:
        lines += ['', '| 方案 | 適合的體驗 |', '|---|---|']
        lines += ['| ' + text(row['name']) + ' | ' + text(row.get('description') or '方案內容待網站確認') + ' |' for row in plans['items']]
        if not plans['items']:
            lines.append('目前沒有啟用中的方案，請稍後再確認。')
    else:
        lines.append('方案清單暫時無法完整取得，可先[查看方案](https://www.jessicakylin.com/plans)，我會協助你比較。')
    if any(row.get('isDemo') for result in (stores, plans) if result['ok'] for row in result['items']):
        lines += ['', '目前選項為 KINU TABI 專案示範設定。']
    lines += ['', '想去哪個城市、幾位體驗呢？還沒決定方案也沒關係，我可以依人數與是否想拍照幫你推薦。']
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--welcome', action='store_true', help='Render complete unfiltered stores and plans for every new booking')
    parser.add_argument('--city', choices=('tokyo', 'kyoto'))
    parser.add_argument('--kind', action='append', choices=KINDS)
    args = parser.parse_args()
    if args.welcome:
        if args.city or args.kind:
            parser.error('--welcome always lists all stores and plans; do not combine with filters')
        with ThreadPoolExecutor(max_workers=2) as pool:
            pending = {kind: pool.submit(read_catalog, kind) for kind in ('stores', 'plans')}
            results = {kind: future.result() for kind, future in pending.items()}
        print(welcome_message(results), flush=True)
        return 0 if all(result['ok'] for result in results.values()) else 2
    kinds = list(dict.fromkeys(args.kind or KINDS))
    results = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        pending = [pool.submit(read_catalog, kind, args.city) for kind in kinds]
        for future in as_completed(pending):
            result = future.result()
            results.append(result)
            print(json.dumps(result, ensure_ascii=False), flush=True)
    print(json.dumps({'checkedAtUTC': datetime.now(timezone.utc).isoformat(),
                      'allSucceeded': all(result['ok'] for result in results),
                      'readOnly': True}), flush=True)
    return 0 if all(result['ok'] for result in results) else 2


if __name__ == '__main__':
    raise SystemExit(main())
