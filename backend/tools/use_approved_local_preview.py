"""Reuse 5173 for the pinned public build; never modify the development tree."""
from datetime import datetime, timezone
import argparse, hashlib, json, os, re, shlex, shutil, signal, subprocess, sys, time
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[2]
DEV = ROOT / 'kinu-tabi-react'
parser=argparse.ArgumentParser()
parser.add_argument('--release',default='KT-20261023-card-alignment-f299b08')
parser.add_argument('--owner',help='Conversation holding the shared publication lock')
options=parser.parse_args()
assert re.fullmatch(r'KT-[A-Za-z0-9-]+',options.release)
RELEASE = ROOT / 'backups/releases' / options.release
SOURCE = ROOT / 'kinu-tabi-release'
NODE = shutil.which('node')

def development_hashes():
    files = list((DEV / 'src').rglob('*')) + [DEV / 'vite.config.ts', DEV / 'package.json']
    return {str(p.relative_to(DEV)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files if p.is_file()}

def main():
    os.umask(0o077)
    manifest = json.loads((RELEASE / 'manifest.json').read_text())
    if (ROOT/'.kinu-release/published.json').exists():
        sys.path.insert(0,str(ROOT/'ops'))
        from release_guard import ReleaseGuard
        guard=ReleaseGuard(ROOT/'.kinu-release')
        if guard.state().get('frontendDelivery', {}).get('mode') == 'shared-canonical':
            raise RuntimeError('5173 follows the canonical frontend; do not replace it with a pinned copy')
        lock=guard.owned(options.owner)
        assert lock['candidate']==manifest['sourceCommit'],'Preview candidate differs from active publication'
        assert lock.get('publicationStarted'),'Mark the owned publication as started before switching 5173'
        guard.validate_candidate(lock['candidate'])
    assert subprocess.check_output(['git','rev-parse','HEAD'],cwd=SOURCE,text=True).strip() == manifest['sourceCommit']
    before = development_hashes()
    checkpoint = ROOT / 'backups/restore-points' / ('KT-20261023-preview-'+manifest['sourceCommit'][:7])
    checkpoint.mkdir(parents=True, exist_ok=False)
    shutil.copytree(DEV / 'src', checkpoint / 'src')
    shutil.copy2(DEV / 'vite.config.ts', checkpoint / 'vite.config.ts')
    (checkpoint / 'development-source-hashes.json').write_text(json.dumps(before, indent=2))
    existing = subprocess.check_output(['lsof','-nP','-iTCP:5173','-sTCP:LISTEN','-t'],text=True).strip().splitlines()
    assert len(existing) == 1
    pid = int(existing[0])
    command = subprocess.check_output(['ps','-p',str(pid),'-o','command='],text=True).strip()
    assert ((str(DEV / 'node_modules/.bin/vite') in command and '--port 5173' in command)
            or (str(DEV/'node_modules/vite/bin/vite.js') in command
                and 'preview --config '+str(ROOT/'backups/releases')+'/' in command))
    previous_argv=shlex.split(command)
    (checkpoint / 'previous-server.json').write_text(json.dumps({'pid':pid,'cwd':str(DEV),'command':command},indent=2))
    shutil.copytree(SOURCE / 'react/public', RELEASE / 'web', dirs_exist_ok=True)
    for path, meta in manifest['files'].items():
        assert hashlib.sha256((RELEASE / 'web' / path).read_bytes()).hexdigest() == meta['sha256']
    config = RELEASE / 'preview.config.mjs'
    config.write_text('export default ' + json.dumps({'root':str(RELEASE),'build':{'outDir':'web'},
        'preview':{'host':'127.0.0.1','port':5173,'strictPort':True,
                   'proxy':{'/api':{'target':'https://www.jessicakylin.com','changeOrigin':True,'secure':True}}}}) + '\n')
    os.kill(pid, signal.SIGTERM)
    for _ in range(30):
        listening = subprocess.run(['lsof','-nP','-iTCP:5173','-sTCP:LISTEN','-t'],capture_output=True)
        if not listening.stdout.strip():
            break
        time.sleep(.2)
    else:
        raise RuntimeError('5173 did not stop; no replacement started')
    with (RELEASE / 'preview.log').open('ab') as log:
        process = subprocess.Popen([NODE,str(DEV/'node_modules/vite/bin/vite.js'),'preview','--config',str(config)],
                                   cwd=RELEASE,stdout=log,stderr=log,start_new_session=True)
    try:
        for _ in range(40):
            try:
                with urlopen('http://127.0.0.1:5173/looks',timeout=3) as response:
                    content=response.read()
                assert hashlib.sha256(content).hexdigest() == manifest['files']['index.html']['sha256']
                break
            except Exception:
                if process.poll() is not None:
                    raise RuntimeError('Pinned preview exited')
                time.sleep(.25)
        else:
            raise RuntimeError('Pinned preview did not become ready')
        with urlopen('http://127.0.0.1:5173/api/health',timeout=30) as response:
            assert json.load(response)['data']['schemaVersion']=='0019_image_edits'
        assert development_hashes()==before
        proof={'passed':True,'sourceCommit':manifest['sourceCommit'],'port':5173,'additionalPorts':[],
               'previewPid':process.pid,'developmentSourceUnchanged':True,'developmentFilesVerified':len(before),
               'apiTarget':'https://www.jessicakylin.com','checkpoint':str(checkpoint),
               'checkedAtUTC':datetime.now(timezone.utc).isoformat(),'googleCalls':0,'payments':0}
        (RELEASE/'local-preview.json').write_text(json.dumps(proof,indent=2)+'\n')
        print(json.dumps(proof))
    except Exception:
        process.terminate()
        with (checkpoint/'rollback-dev.log').open('ab') as log:
            subprocess.Popen(previous_argv,
                             cwd=DEV,stdout=log,stderr=log,start_new_session=True)
        raise

if __name__=='__main__':
    main()
