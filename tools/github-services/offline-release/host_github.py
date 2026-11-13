"""Host reads the sole private GitHub authority using a fixed read-only SSH key.

No write API, runner-supplied snapshot, proxy, redirect, retry, token discovery,
or credential creation. Installation must provision the fixed root-only file
with read-only repository access separately. HTTPS is an injected test/alternate
transport; the default uses SSH. This module does not install credentials.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

from common import need, sha, Stop
from shared_store import PREFIX, STATE, BRANCH, blob_sha

TOKEN_PATH = Path('/opt/kinu/cd/github-read-token')
KEY_PATH = Path('/opt/kinu/cd/github-read-key')
KNOWN_HOSTS = Path('/opt/kinu/cd/github-known-hosts')
API = 'https://api.github.com'
LIMIT = 800000
REF = PREFIX + 'git/ref/heads/' + BRANCH


class AuthorityChanged(Stop):
    """The branch moved during a read; no snapshot may authorize a mutation."""


def protected_token():
    need(os.geteuid() == 0, '主機讀鎖程式必須由受保護身分執行')
    for path in [*reversed(TOKEN_PATH.parents), TOKEN_PATH]:
        s = path.lstat()
        need(not stat.S_ISLNK(s.st_mode) and s.st_uid == 0 and s.st_mode & 0o022 == 0,
             '讀鎖憑證及父目錄未受root保護')
    fd = os.open(TOKEN_PATH, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as file:
        s = os.fstat(file.fileno())
        need(stat.S_ISREG(s.st_mode) and s.st_uid == 0 and s.st_mode & 0o077 == 0 and
             s.st_nlink == 1 and 1 <= s.st_size <= 512, '讀鎖憑證檔案權限或型態不符')
        raw = file.read(513).strip()
    need(re.fullmatch(rb'[A-Za-z0-9_]+', raw) is not None, '讀鎖憑證格式不符')
    return raw.decode('ascii')


def protected_ssh_files():
    need(os.geteuid() == 0, '主機讀鎖程式必須由受保護身分執行')
    for file in (KEY_PATH, KNOWN_HOSTS):
        for path in [*reversed(file.parents), file]:
            s = path.lstat()
            need(not stat.S_ISLNK(s.st_mode) and s.st_uid == 0 and s.st_mode & 0o022 == 0,
                 '讀鎖金鑰、固定主機公鑰或父目錄未受root保護')
        s = file.stat()
        need(stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and 0 < s.st_size < 16000,
             '讀鎖SSH檔案不符')
        if file == KEY_PATH: need(s.st_mode & 0o077 == 0, '主機私鑰只可由root讀取')


class HostGitReader:
    """Private deploy key remains on this host; it can only read the one repository.

    Commands have fixed arguments and a clean environment. The key must be
    registered as read-only in GitHub before this transport can work. Creating or
    registering credentials is intentionally not part of this reader.
    """
    REPOSITORY = 'git@github.com:jessicaKY/kinu-tabi.git'

    def __init__(self, run=subprocess.run):
        protected_ssh_files()
        self.run = run

    def git(self, args, directory=None):
        env = {'PATH': '/usr/bin:/bin', 'HOME': '/nonexistent', 'LANG': 'C.UTF-8',
               'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': '/dev/null',
               'GIT_TERMINAL_PROMPT': '0', 'GIT_ALLOW_PROTOCOL': 'ssh',
               'GIT_SSH_COMMAND': '/usr/bin/ssh -F /dev/null -i ' + str(KEY_PATH) +
               ' -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=yes'
               ' -o GlobalKnownHostsFile=/dev/null -o UserKnownHostsFile=' + str(KNOWN_HOSTS) +
               ' -o ForwardAgent=no -o ConnectTimeout=10'}
        result = self.run(['/usr/bin/git', '-c', 'core.hooksPath=/dev/null', *args],
                          capture_output=True, timeout=20, cwd=directory, env=env)
        need(result.returncode == 0, 'GitHub SSH讀鎖失敗；禁止使用快取或重送發布')
        need(len(result.stdout) <= LIMIT, 'GitHub讀鎖輸出超過上限')
        return result.stdout

    def __call__(self, path):
        if path == REF:
            raw = self.git(['ls-remote', '--exit-code', self.REPOSITORY, 'refs/heads/' + BRANCH])
            parts = raw.decode('ascii').strip().split('\t')
            need(len(parts) == 2 and sha(parts[0], 40) and parts[1] == 'refs/heads/' + BRANCH,
                 'GitHub SSH權威分支不符')
            return {'ref': parts[1], 'object': {'type': 'commit', 'sha': parts[0]}}
        prefix = PREFIX + 'contents/' + STATE + '?ref='
        need(path.startswith(prefix) and sha(path[len(prefix):], 40), '只允許固定GitHub狀態檔案')
        revision = path[len(prefix):]
        # A new empty repository on every read: never fall back to an old clone.
        with tempfile.TemporaryDirectory(prefix='kinu-authority-') as directory:
            self.git(['init', '--bare', directory])
            self.git(['fetch', '--depth=1', '--no-tags', self.REPOSITORY,
                      'refs/heads/' + BRANCH], directory)
            actual = self.git(['rev-parse', 'FETCH_HEAD'], directory).decode().strip()
            if actual != revision: raise AuthorityChanged('抓取期間GitHub權威分支改變')
            mode = self.git(['ls-tree', revision, '--', STATE], directory).decode().strip()
            need(re.fullmatch('100644 blob [0-9a-f]{40}\t' + re.escape(STATE), mode),
                 '權威狀態不是普通Git檔案')
            raw = self.git(['show', revision + ':' + STATE], directory)
            need(blob_sha(raw) == mode.split()[2], '權威Git物件雜湊不符')
        return {'type': 'file', 'path': STATE, 'encoding': 'base64', 'size': len(raw),
                'content': base64.b64encode(raw).decode(), 'sha': blob_sha(raw)}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        need(key not in result, 'JSON含重複欄位')
        result[key] = value
    return result


class GitHubReader:
    def __init__(self, token):
        need(isinstance(token, str) and re.fullmatch('[A-Za-z0-9_]{1,512}', token), '讀鎖憑證格式不符')
        self._token = token
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

    def __call__(self, path):
        allowed_content = re.fullmatch(re.escape(PREFIX + 'contents/' + STATE + '?ref=') + '[0-9a-f]{40}', path)
        need(path == REF or allowed_content, '只允許固定GitHub狀態與分支讀取')
        request = urllib.request.Request(API + path, method='GET', headers={
            'Authorization': 'Bearer ' + self._token,
            'Accept': 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28',
            'User-Agent': 'kinu-host-authority', 'Cache-Control': 'no-cache',
        })
        try:
            with self._opener.open(request, timeout=10) as response:
                need(response.status == 200 and response.geturl() == API + path, 'GitHub讀鎖回應不符')
                raw = response.read(LIMIT + 1)
                need(len(raw) <= LIMIT, 'GitHub狀態超過上限')
                return json.loads(raw, object_pairs_hook=unique_object)
        except urllib.error.HTTPError as error:
            error.close()
            raise RuntimeError('GitHub讀鎖失敗；禁止執行或使用快取') from None
        except (urllib.error.URLError, TimeoutError, OSError):
            raise RuntimeError('GitHub讀鎖連線失敗；禁止執行或使用快取') from None


def read_authority(get, clock=time.time):
    """Pin an immutable commit and reject a concurrent branch change (three GETs)."""
    started = clock()
    def head():
        ref = get(REF)
        need(ref.get('ref') == 'refs/heads/' + BRANCH and
             ref.get('object', {}).get('type') == 'commit' and sha(ref['object'].get('sha'), 40),
             'GitHub權威分支不符')
        return ref['object']['sha']
    revision = head()
    value = get(PREFIX + 'contents/' + STATE + '?ref=' + revision)
    need(value.get('type') == 'file' and value.get('path') == STATE and
         value.get('encoding') == 'base64' and isinstance(value.get('content'), str), 'GitHub權威檔案不符')
    raw = base64.b64decode(''.join(value['content'].split()), validate=True)
    need(len(raw) <= 512000 and blob_sha(raw) == value.get('sha') and
         value.get('size') == len(raw), 'GitHub權威內容雜湊不符')
    state = json.loads(raw, object_pairs_hook=unique_object)
    if head() != revision: raise AuthorityChanged('讀取期間共用狀態改變；停止，不自動重試')
    observed = clock()
    need(0 <= observed - started <= 30, '主機讀鎖超時或時鐘倒退')
    need(state.get('authority') == 'github' and state.get('enabled') is True and
         state.get('macPublisherEnabled') is False, '不是唯一GitHub發布權威')
    return state, {'revision': revision, 'stateBlobSha': value['sha'],
                   'stateSha256': hashlib.sha256(raw).hexdigest(), 'observedAt': observed}


def verify_execution(bundle, get=None, clock=time.time):
    # Credential loading is deferred until real host execution, never on import.
    import host_authority
    state, proof = read_authority(get if get is not None else HostGitReader(), clock)
    result = host_authority.verify(bundle, state, proof['observedAt'], clock())
    return dict(result, authorityRead=proof)
