"""GitHub CAS / atomic archive adapter, tested with a local fake API only.

No default transport, credential discovery or executable CLI exists. The fixed
repository/branch/state path match the active frontend controller exactly.
"""
import base64
import copy
import hashlib
import json
from common import need, sha
from evidence_store import canonical

REPO = 'jessicaKY/kinu-tabi'
BRANCH = 'cd/state'
STATE = 'release-state/frontend.json'
PREFIX = '/repos/' + REPO + '/'


def blob_sha(raw):
    return hashlib.sha1(b'blob ' + str(len(raw)).encode() + b'\0' + raw).hexdigest()


class SharedStore:
    def __init__(self, transport):
        self.transport = transport

    def api(self, method, tail, body=None):
        # No retry here, including GET: caller may explicitly inspect after failure.
        return self.transport(method, PREFIX + tail, copy.deepcopy(body))

    def read(self):
        return self.read_at('cd%2Fstate')

    def read_at(self, revision):
        value = self.api('GET', 'contents/' + STATE + '?ref=' + revision)
        need(value['type'] == 'file' and value['path'] == STATE and value['encoding'] == 'base64', '狀態格式不符')
        raw = base64.b64decode(value['content'], validate=False)
        need(len(raw) <= 512000 and blob_sha(raw) == value['sha'], '狀態hash或大小不符')
        return json.loads(raw), value['sha']

    def write(self, expected, state, message='Service release state transition'):
        need(sha(expected, 40), '缺少原狀態版本')
        raw = canonical(state); need(len(raw) <= 512000, '狀態需封存')
        result = self.api('PUT', 'contents/' + STATE, {
            'branch': BRANCH, 'sha': expected, 'message': message,
            'content': base64.b64encode(raw).decode()})
        need(result['content']['path'] == STATE and result['content']['sha'] == blob_sha(raw), '寫入結果不明')
        return result['content']['sha']

    def archive(self, expected, state, record, receipts):
        """Commit evidence and final state together; never force-update a ref."""
        ticket = record['ticket']; need(sha(ticket) and sha(expected, 40), '封存批次不符')
        head = self.api('GET', 'git/ref/heads/' + BRANCH)['object']['sha']
        need(sha(head, 40), '遠端分支版本不符')
        _, observed = self.read_at(head)
        need(observed == expected, '共用鎖已變，停止封存')
        parent = self.api('GET', 'git/commits/' + head)
        base = 'release-state/service-records/' + ticket
        files = {STATE: state, base + '/transaction.json': record}
        need(len(canonical(state)) <= 512000, '狀態需先封存，不可超過讀取上限')
        for key, value in receipts.items():
            need(sha(key) and hashlib.sha256(canonical(value)).hexdigest() == key, '封存證據不符')
            files[base + '/evidence/' + key + '.json'] = value
        need(sum(len(canonical(x)) for x in files.values()) <= 2_000_000, '封存需分批審查')
        tree = self.api('POST', 'git/trees', {'base_tree': parent['tree']['sha'], 'tree': [
            {'path': path, 'mode': '100644', 'type': 'blob', 'content': canonical(value).decode()}
            for path, value in sorted(files.items())]})
        need(sha(tree['sha'], 40), '封存tree不符')
        commit = self.api('POST', 'git/commits', {'tree': tree['sha'], 'parents': [head],
                          'message': 'Archive verified service release and complete shared state'})
        need(sha(commit['sha'], 40), '封存commit不符')
        result = self.api('PATCH', 'git/refs/heads/' + BRANCH, {'sha': commit['sha'], 'force': False})
        need(result['object']['sha'] == commit['sha'], '封存回應不明，只能查詢不能重送發布')
        return commit['sha']
