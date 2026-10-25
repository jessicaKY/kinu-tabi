"""Pin and archive the already approved Vercel production bundle; GETs only."""
from datetime import datetime, timezone
import argparse, hashlib, json, re
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[2]
ORIGIN = 'https://www.jessicakylin.com'
parser = argparse.ArgumentParser()
parser.add_argument('--release', default='KT-20261023-card-alignment-f299b08')
parser.add_argument('--commit', default='f299b0885e6b272d418ab400f9cab9de16baa751')
parser.add_argument('--deployment', default='H5feUjMkLLTatx4TLfPrZqrs39NV')
parser.add_argument('--asset', action='append', default=[])
options = parser.parse_args()
assert re.fullmatch(r'KT-[A-Za-z0-9-]+', options.release) and re.fullmatch(r'[0-9a-f]{40}', options.commit)
OUT = ROOT / 'backups/releases' / options.release
OUT.mkdir(parents=True, exist_ok=True)
FILES = {}

def get(path):
    with urlopen(ORIGIN + '/' + path, timeout=30) as response:
        assert response.url == ORIGIN + '/' + path
        content = response.read()
        assert path == 'index.html' or 'text/html' not in response.headers.get('Content-Type', '')
    target = OUT / 'web' / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    FILES[path] = {'sha256': hashlib.sha256(content).hexdigest(), 'bytes': len(content)}
    return '' if path.endswith(('.woff2','.webp')) else content.decode()

html = get('index.html')
queue = set(re.findall(r'(assets/[A-Za-z0-9_-]+\.(?:js|css))', html))
while queue:
    path = queue.pop()
    if path in FILES:
        continue
    value = get(path)
    for name in re.findall(r'''["'](?:\./|/?assets/)([A-Za-z0-9_-]+-[A-Za-z0-9_-]{8}\.(?:js|css))["']''', value):
        if 'assets/' + name not in FILES:
            queue.add('assets/' + name)
assert len(FILES) >= 10
account = next((OUT / 'web' / p).read_text() for p in FILES if p.startswith('assets/Account-'))
assert 'flex h-full min-w-0 flex-col' in account and 'mt-auto' in account
for path in options.asset:
    assert path in ('assets/asakusa-noto-serif-jp-600.woff2','assets/asakusa-font-OFL.txt','assets/stores/tokyo-asakusa.webp','assets/stores/kyoto-gion.webp')
    get(path)
manifest = {'sourceCommit': options.commit,
            'deployment': options.deployment, 'origin': ORIGIN,
            'createdAtUTC': datetime.now(timezone.utc).isoformat(), 'files': FILES}
(OUT / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
print(json.dumps({'files': len(FILES), 'manifest': str(OUT / 'manifest.json')}))
