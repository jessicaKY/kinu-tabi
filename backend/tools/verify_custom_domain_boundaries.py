"""Small sequential anonymous GET checks, not a load test or a full security audit."""
import json
import time
from datetime import datetime, timezone
from pathlib import Path
import httpx

BASE = 'https://www.jessicakylin.com'
CASES = [
    ('/api/stores', {200}, True),
    ('/api/account', {401, 403, 404, 405}, False),
    ('/api/bookings', {401, 403}, False),
    ('/api/looks', {401, 403}, False),
    ('/api/admin/inventory', {401, 403}, False),
    ('/api/admin/slots', {401, 403}, False),
    ('/api/booking-drafts/qa-nonexistent-20261023', {401, 403}, False),
    ('/api/mcp/ping', {401, 403}, False),
]


def main():
    checks = []
    with httpx.Client(timeout=30, follow_redirects=False) as client:
        for path, allowed, public in CASES:
            started = time.monotonic()
            response = client.get(BASE + path)
            checks.append({'path': path, 'method': 'GET', 'status': response.status_code,
                           'passed': response.status_code in allowed,
                           'public': public, 'elapsedMs': round((time.monotonic()-started)*1000),
                           'contentType': response.headers.get('content-type'),
                           'cacheControl': response.headers.get('cache-control'),
                           'nosniff': response.headers.get('x-content-type-options'),
                           'hsts': response.headers.get('strict-transport-security')})
    proof = {'checkedAtUTC': datetime.now(timezone.utc).isoformat(), 'base': BASE,
             'TLSVerified': True, 'requests': len(checks), 'concurrency': 1, 'writes': 0,
             'scope': 'anonymous HTTP boundaries only; not member isolation, load, or rate-limit acceptance',
             'checks': checks, 'passed': all(c['passed'] for c in checks)}
    path = Path(__file__).resolve().parents[1] / 'docs/custom-domain-anonymous-boundaries-2026-10-23.json'
    path.write_text(json.dumps(proof, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps(proof, ensure_ascii=False))
    if not proof['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
