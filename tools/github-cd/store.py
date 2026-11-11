"""One fixed GitHub file, updated only with its observed blob SHA."""
import base64
import json
import re
import urllib.error
import urllib.request
from core import need, canonical, decode, Stop, digest
from adapters import NoRedirect

REPO = 'jessicaKY/kinu-tabi'
BRANCH = 'cd/state'
PATH = 'release-state/frontend.json'
ENDPOINT = 'https://api.github.com/repos/' + REPO + '/contents/' + PATH


class Store:
    def __init__(self, token):
        self.token = token

    def api(self, body=None):
        url = ENDPOINT + ('?ref=cd%2Fstate' if body is None else '')
        payload = canonical(body) if body is not None else None
        req = urllib.request.Request(url, data=payload, method='GET' if body is None else 'PUT',
              headers={'Authorization': 'Bearer ' + self.token, 'Accept': 'application/vnd.github+json',
                       'Content-Type': 'application/json', 'User-Agent': 'kinu-github-cd'})
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
            with opener.open(req, timeout=30) as response:
                return decode(response.read(2 * 1024 * 1024 + 1))
        except (urllib.error.URLError, TimeoutError):
            raise Stop('GitHub 發布紀錄未確認寫入；先查紀錄，不自動重送') from None

    def read(self):
        data = self.api()
        need(data.get('type') == 'file' and data.get('path') == PATH and data.get('encoding') == 'base64' and
             re.fullmatch('[0-9a-f]{40}', data.get('sha', '')), 'GitHub 發布紀錄格式不符')
        raw = base64.b64decode(data['content'])
        need(len(raw) <= 512000, '發布紀錄需先封存，不能覆蓋舊紀錄')
        return decode(raw), data['sha']

    def write(self, expected, state, message):
        need(re.fullmatch('[0-9a-f]{40}', expected) is not None, '缺少原紀錄版本')
        raw = canonical(state)
        need(len(raw) <= 512000, '發布紀錄需先封存')
        data = self.api({'branch': BRANCH, 'sha': expected, 'message': message,
                         'content': base64.b64encode(raw).decode()})
        content = data.get('content') or {}
        need(content.get('path') == PATH and re.fullmatch('[0-9a-f]{40}', content.get('sha', '')), 'GitHub 未確認紀錄寫入')
        return content['sha']

    def complete(self, expected, state, completed):
        """Atomically archive evidence and advance state; never overwrite a newer ref."""
        def call(method, tail, body=None):
            req = urllib.request.Request('https://api.github.com/repos/' + REPO + '/' + tail,
                data=canonical(body) if body is not None else None, method=method,
                headers={'Authorization': 'Bearer ' + self.token, 'Accept': 'application/vnd.github+json',
                         'Content-Type': 'application/json', 'User-Agent': 'kinu-github-cd'})
            try:
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
                with opener.open(req, timeout=30) as response: return decode(response.read(2 * 1024 * 1024 + 1))
            except (urllib.error.URLError, TimeoutError):
                raise Stop('封存回應未確認；先查同一批狀態，不重新提升') from None
        head = call('GET', 'git/ref/heads/' + BRANCH)['object']['sha']
        observed = call('GET', 'contents/' + PATH + '?ref=' + head)
        need(observed['sha'] == expected, '發布鎖已變，停止封存')
        parent = call('GET', 'git/commits/' + head)
        prefix = 'release-state/records/' + completed['ticketDigest']
        manifest = {'sourceCommit': completed['ticket']['request']['sourceCommit'],
                    'deployment': completed['ticket']['request']['deployment'],
                    'files': completed['ticket']['request']['files']}
        files = {prefix + '/manifest.json': manifest, prefix + '/report.json': completed['report'],
                 prefix + '/transaction.json': completed}
        evidence = {'manifest': prefix + '/manifest.json', 'report': prefix + '/report.json',
                    'manifestSha256': digest(manifest), 'reportSha256': digest(completed['report'])}
        state['published'].update(manifest=evidence['manifest'], acceptanceReport=evidence['report'], cloudEvidence=evidence)
        state['history'][-1] = {'ticketDigest': completed['ticketDigest'], 'completedAt': completed['completedAt'],
            'sourceCommit': manifest['sourceCommit'], 'deployment': manifest['deployment'],
            'publishRun': completed['publishRun'], 'record': prefix + '/transaction.json'}
        files[PATH] = state
        tree = call('POST', 'git/trees', {'base_tree': parent['tree']['sha'], 'tree': [
            {'path': p, 'mode': '100644', 'type': 'blob', 'content': canonical(v).decode()} for p, v in files.items()]})
        commit = call('POST', 'git/commits', {'tree': tree['sha'], 'parents': [head],
            'message': 'Complete verified publication and archive immutable evidence'})
        call('PATCH', 'git/refs/heads/' + BRANCH, {'sha': commit['sha'], 'force': False})
