"""Read-only, bounded parallel byte checks for one build across four entries."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import argparse
import hashlib
import json
import re
from pathlib import Path
from time import monotonic
from urllib.request import urlopen
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
ORIGINS = ('https://www.jessicakylin.com', 'https://kinu-tabi.vercel.app',
           'https://43.213.13.28', 'http://127.0.0.1:5173')


def verify(manifest, routes=(), schema='0019_image_edits', workers=8):
    started = monotonic()
    report = {'sourceCommit': manifest['sourceCommit'],
              'checkedAtUTC': datetime.now(timezone.utc).isoformat(),
              'googleCalls': 0, 'payments': 0, 'newPorts': [], 'entries': []}
    routes = tuple(dict.fromkeys(('/looks', *routes)))
    if not all(route.startswith('/') and not route.startswith('//')
               and '?' not in route and '#' not in route for route in routes):
        raise ValueError('Routes must be absolute paths without query or fragment')
    failures = []

    def check(origin, path, meta=None):
        with urlopen(origin + path, timeout=30) as response:
            value = response.read()
        if meta is None:
            actual = json.loads(value)['data']['schemaVersion']
            if actual != schema:
                raise ValueError(f'{origin}{path}: schema {actual!r} != {schema!r}')
        elif len(value) != meta['bytes'] or hashlib.sha256(value).hexdigest() != meta['sha256']:
            raise ValueError(f'{origin}{path}: build bytes/hash mismatch')

    # One shared pool caps the total requests across all origins.
    with ThreadPoolExecutor(max_workers=max(1, min(workers, 8))) as pool:
        pending = {}
        failed_by_origin = {origin: set() for origin in ORIGINS}
        for origin in ORIGINS:  # Primary domain is submitted and reported first.
            jobs = [(path, pool.submit(check, origin, '/' + path, meta))
                    for path, meta in manifest['files'].items()]
            jobs += [(route, pool.submit(check, origin, route, manifest['files']['index.html']))
                     for route in routes]
            jobs.append(('/api/health', pool.submit(check, origin, '/api/health')))
            pending.update({future: (origin, path) for path, future in jobs})
        for future in as_completed(pending):
            origin, path = pending[future]
            try:
                future.result()
            except Exception as error:
                failed_by_origin[origin].add(path)
                failures.append({'origin': origin, 'path': path,
                                 'failureType': type(error).__name__, 'failure': str(error)})
            print(json.dumps({'event': 'checked', 'origin': origin, 'path': path,
                              'passed': path not in failed_by_origin[origin]}), flush=True)
        for origin in ORIGINS:
            failed = failed_by_origin[origin]
            report['entries'].append({
                'origin': origin,
                'buildFilesMatched': sum(path not in failed for path in manifest['files']),
                'looksRouteMatched': '/looks' not in failed,
                'schema': schema if '/api/health' not in failed else None,
                'routesMatched': {route: route not in failed for route in routes},
            })
    report['passed'] = not failures
    if failures:
        report['failures'] = failures
        report.update(failureType=failures[0]['failureType'], failure=failures[0]['failure'])
    report['durationSeconds'] = round(monotonic() - started, 3)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--release', required=True)
    parser.add_argument('--route', action='append', default=[])
    parser.add_argument('--schema', default='0019_image_edits')
    parser.add_argument('--workers', type=int, choices=range(1, 9), default=8)
    parser.add_argument('--report', type=Path)
    options = parser.parse_args()
    if not re.fullmatch(r'KT-[A-Za-z0-9-]+', options.release):
        parser.error('Invalid release ID')
    manifest = json.loads((ROOT / 'backups/releases' / options.release / 'manifest.json').read_text())
    report = verify(manifest, options.route, options.schema, options.workers)
    date = datetime.now(ZoneInfo('Asia/Taipei')).date().isoformat()
    target = options.report or ROOT / 'kinu-tabi-backend/docs' / f"four-entry-frontend-{manifest['sourceCommit'][:7]}-{date}.json"
    target.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
