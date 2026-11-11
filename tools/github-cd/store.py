"""One fixed GitHub file, updated only with its observed blob SHA."""
import base64
import json
import re
import urllib.error
import urllib.request
from core import need, canonical, decode, Stop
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
