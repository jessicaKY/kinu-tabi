"""Copy only pinned public build assets; retain old files, env and all containers."""
from datetime import datetime, timezone
import hashlib, json, os, re, shutil, subprocess
from pathlib import Path
from urllib.request import urlopen

PINNED_MANIFEST = None  # Replaced by the local command assembler, never inferred on host.
PREVIOUS_INDEX_SHA256 = None
WEB = Path('/opt/kinu/current/web')
BACKUP = Path('/opt/kinu/runtime/frontend-sync') / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')

def sha(content):
    return hashlib.sha256(content).hexdigest()

def state():
    containers = subprocess.check_output(['docker','ps','--format','{{.ID}} {{.Names}}'], text=True)
    return sha(Path('/opt/kinu/runtime/app.env').read_bytes()), sorted(containers.splitlines())

def main():
    assert re.fullmatch(r'[0-9a-f]{40}', PINNED_MANIFEST['sourceCommit'])
    assert PINNED_MANIFEST['origin'] == 'https://www.jessicakylin.com'
    previous = (WEB / 'index.html').read_bytes()
    assert sha(previous) == PREVIOUS_INDEX_SHA256, 'AWS frontend changed; stop for review'
    before = state()
    os.umask(0o077)
    BACKUP.mkdir(parents=True, exist_ok=False)
    shutil.copytree(WEB, BACKUP / 'web-before')
    staged = BACKUP / 'staged'
    for relative, metadata in PINNED_MANIFEST['files'].items():
        assert (relative == 'index.html' or re.fullmatch(r'assets/[A-Za-z0-9_-]+\.(js|css)', relative)
                or relative in ('assets/asakusa-noto-serif-jp-600.woff2','assets/asakusa-font-OFL.txt','assets/stores/tokyo-asakusa.webp','assets/stores/kyoto-gion.webp'))
        url = PINNED_MANIFEST['origin'] + '/' + relative
        with urlopen(url, timeout=30) as response:
            assert response.url == url
            content = response.read()
        assert len(content) == metadata['bytes'] and sha(content) == metadata['sha256'], relative
        target = staged / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        existing = WEB / relative
        if relative != 'index.html' and existing.exists():
            assert sha(existing.read_bytes()) == metadata['sha256'], 'Hashed filename collision'
    changed = False
    try:
        for relative in PINNED_MANIFEST['files']:
            if relative == 'index.html':
                continue
            destination = WEB / relative
            if not destination.exists():
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.parent.chmod(0o755)
                shutil.copyfile(staged / relative, destination)
                destination.chmod(0o644)
        changed = True
        temporary = WEB / 'index.frontend-sync.tmp'
        shutil.copyfile(staged / 'index.html', temporary)
        temporary.chmod(0o644)
        os.replace(temporary, WEB / 'index.html')
        assert before == state(), 'Runtime changed during static sync'
        for relative, metadata in PINNED_MANIFEST['files'].items():
            assert sha((WEB / relative).read_bytes()) == metadata['sha256']
        proof = {'passed': True, 'sourceCommit': PINNED_MANIFEST['sourceCommit'],
                 'deployment': PINNED_MANIFEST['deployment'], 'filesMatched': len(PINNED_MANIFEST['files']),
                 'runtimeEnvUnchanged': True, 'containersUnchanged': True, 'oldAssetsRetained': True,
                 'backupDirectory': str(BACKUP), 'googleCalls': 0, 'payments': 0,
                 'indexSHA256': sha((WEB / 'index.html').read_bytes())}
        (BACKUP / 'manifest.json').write_text(json.dumps(PINNED_MANIFEST, indent=2))
        (BACKUP / 'publication.json').write_text(json.dumps(proof, indent=2))
        print(json.dumps(proof))
    except Exception:
        if changed:
            temporary = WEB / 'index.frontend-rollback.tmp'
            temporary.write_bytes(previous)
            temporary.chmod(0o644)
            os.replace(temporary, WEB / 'index.html')
        raise

if __name__ == '__main__':
    main()
