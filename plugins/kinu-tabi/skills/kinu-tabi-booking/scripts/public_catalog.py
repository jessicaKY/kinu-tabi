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
        return {'kind': kind, 'ok': True, 'url': url, 'items': rows,
                'availabilityVerified': False}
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
    return {'kind': kind, 'ok': False, 'url': url, 'errorKind': category,
            'nextStep': 'Use platform-permitted network access or the official selection page; preserve other selections.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--city', choices=('tokyo', 'kyoto'))
    parser.add_argument('--kind', action='append', choices=KINDS)
    args = parser.parse_args()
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
