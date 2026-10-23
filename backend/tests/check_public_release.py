"""Low-volume, unauthenticated GET checks; never creates bookings or calls AI."""
from datetime import datetime, timezone
import argparse
import json
from pathlib import Path
import urllib.error
import urllib.request

BASE = 'https://kinu-tabi.vercel.app'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--base', default=BASE, choices=('https://kinu-tabi.vercel.app', 'https://www.jessicakylin.com'))
    parser.add_argument('--expected-schema', default='0018_selected_outfit_reference')
    parser.add_argument('--expected-ai', choices=('enabled', 'disabled'), default='disabled')
    options = parser.parse_args()
    report = {'checkedAtUTC': datetime.now(timezone.utc).isoformat(), 'base': options.base,
              'expectedSchema': options.expected_schema,
              'expectedAIEnabled': options.expected_ai == 'enabled',
              'readOnly': True, 'authenticated': False, 'checks': [],
              'limitations': ['No authenticated ownership test', 'No load/rate-limit test',
                              'No real-device test', 'No cloud media/restore rehearsal']}

    def check(path, status=200, predicate=None, origin=None):
        request = urllib.request.Request(options.base + path, headers={
            'Accept': 'application/json', **({'Origin': origin} if origin else {})})
        try:
            response = urllib.request.urlopen(request, timeout=30)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            body = response.read()
            data = json.loads(body)
            headers = response.headers
            conditions = {'status': response.status == status,
                          'json': 'application/json' in headers.get('Content-Type', ''),
                          'uncached': 'no-store' in headers.get('Cache-Control', '').lower()}
            if origin:
                conditions['untrustedOriginNotAllowed'] = not headers.get('Access-Control-Allow-Origin')
            if predicate:
                conditions['payload'] = bool(predicate(data))
            report['checks'].append({'path': path, 'status': response.status,
                                     'nosniffObserved': headers.get('X-Content-Type-Options') == 'nosniff',
                                     'assertions': conditions, 'passed': all(conditions.values())})

    try:
        check('/api/health', predicate=lambda v: v['data']['database'] == 'connected'
              and v['data']['schemaVersion'] == options.expected_schema
              and v['meta']['capabilities']['aiGeneration'] is report['expectedAIEnabled'])
        for path in ['/api/stores', '/api/plans', '/api/kimonos', '/api/belts', '/api/photography-options']:
            check(path, predicate=lambda v: isinstance(v['data'], list) and bool(v['data']))
        for path in ['/api/account', '/api/orders', '/api/bookings', '/api/looks',
                     '/api/admin/me', '/api/admin/inventory', '/api/admin/bookings',
                     '/api/account/mcp-token']:
            check(path, 401, lambda v: 'error' in v and 'data' not in v)
        check('/api/kimonos?gender=invalid', 422, lambda v: v['error']['code'] == 'INVALID_QUERY')
        check('/api/plans', origin='https://untrusted.invalid')
        report['passed'] = all(row['passed'] for row in report['checks'])
    except Exception as error:
        report.update(passed=False, failureType=type(error).__name__)
    target = Path(__file__).resolve().parents[1] / 'docs' / ('public-readonly-acceptance-'
              + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ') + '.json')
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'passed': report['passed'], 'requests': len(report['checks']), 'report': str(target)}))
    if not report['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
