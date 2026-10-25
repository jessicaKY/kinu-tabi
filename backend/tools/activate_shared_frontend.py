"""Switch existing port 5173 to a canonical redirect, under the publication lock."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import signal
import subprocess
import sys
import time
from urllib.request import HTTPRedirectHandler, build_opener

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'ops'))
from release_guard import ReleaseGuard


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--owner', required=True)
    options = parser.parse_args()
    guard = ReleaseGuard(ROOT / '.kinu-release')
    lock = guard.owned(options.owner)
    guard.validate_candidate(lock['candidate'])
    assert lock['publicationStarted'], 'mark-started required'
    backup = ROOT / 'backups/releases/KT-20261024-shared-frontend'
    target = ROOT / 'kinu-tabi-backend/tools/shared_frontend_proxy.mjs'
    ids = subprocess.check_output(['lsof', '-nP', '-iTCP:5173', '-sTCP:LISTEN', '-t'], text=True).split()
    assert len(ids) == 1, 'Expected exactly one existing 5173 server'
    pid = int(ids[0])
    command = subprocess.check_output(['ps', '-p', str(pid), '-o', 'command='], text=True).strip()
    assert str(ROOT / 'kinu-tabi-react/node_modules/vite/bin/vite.js') in command
    assert 'preview --config ' + str(ROOT / 'backups/releases') + '/' in command
    checkpoint = backup / 'local-before.json'
    assert not checkpoint.exists(), 'Activation checkpoint already exists; inspect before retry'
    checkpoint.write_text(json.dumps({'pid': pid, 'command': command, 'cwd': str(ROOT / 'kinu-tabi-react')}, indent=2))
    hashes = {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in (ROOT / 'kinu-tabi-react/src').rglob('*') if p.is_file()}
    os.kill(pid, signal.SIGTERM)
    for _ in range(30):
        if not subprocess.run(['lsof', '-nP', '-iTCP:5173', '-sTCP:LISTEN', '-t'], capture_output=True).stdout.strip():
            break
        time.sleep(.1)
    else:
        raise RuntimeError('Existing 5173 did not exit')
    with (backup / 'local.log').open('ab') as log:
        process = subprocess.Popen([shutil.which('node'), str(target)], cwd=ROOT,
                                   stdout=log, stderr=log, start_new_session=True)
    try:
        from urllib.error import HTTPError
        for _ in range(30):
            try:
                build_opener(NoRedirect).open('http://127.0.0.1:5173/looks?shared=1', timeout=2)
            except HTTPError as error:
                assert error.code == 307
                assert error.headers['Location'] == 'https://www.jessicakylin.com/looks?shared=1'
                break
            except OSError:
                assert process.poll() is None, 'Redirect entry exited'
                time.sleep(.1)
        else:
            raise RuntimeError('Redirect entry did not become ready')
        assert all(hashlib.sha256(Path(p).read_bytes()).hexdigest() == value for p, value in hashes.items())
        proof = {'passed': True, 'frontendMode': 'shared-canonical',
                 'frontendOrigin': 'https://www.jessicakylin.com', 'pid': process.pid,
                 'port': 5173, 'developmentFilesUnchanged': len(hashes), 'checkpoint': str(checkpoint)}
        (backup / 'local-result.json').write_text(json.dumps(proof, indent=2) + '\n')
        print(json.dumps(proof))
    except BaseException:
        process.terminate()
        with (backup / 'local-rollback.log').open('ab') as log:
            subprocess.Popen(shlex.split(command), cwd=ROOT / 'kinu-tabi-react',
                             stdout=log, stderr=log, start_new_session=True)
        raise


if __name__ == '__main__':
    main()
