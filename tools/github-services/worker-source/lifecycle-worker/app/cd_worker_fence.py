"""Durable per-worker intake fence candidate. Not installed in any service.

All processes sharing a worker role MUST use the same protected directory. Runtime
permissions/mounts are an installation requirement, not established by these tests.
No claim is made that this local fence measures DB/provider uncertainty: a separate
trusted collector must also show no unresolved external work before replacement.
"""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import uuid


def need(ok, message):
    if not ok: raise ValueError(message)


def sha(value):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value) is not None


class FileFence:
    def __init__(self, directory, service, image_id):
        self.root = Path(directory)
        need(service in ('hold-expiry', 'payment-reconcile', 'lifecycle-worker', 'try-on-worker'), '服務不符')
        need(isinstance(image_id, str) and image_id.startswith('sha256:') and sha(image_id[7:]), '映像不符')
        st = self.root.lstat()
        need(stat.S_ISDIR(st.st_mode) and not stat.S_ISLNK(st.st_mode) and
             st.st_uid == os.geteuid() and st.st_mode & 0o077 == 0, '控制目錄須由執行身分獨占')
        self.service, self.image_id = service, image_id

    @classmethod
    def from_environment(cls, service):
        return cls(os.environ['KINU_CD_FENCE_DIR'], service, os.environ['KINU_CD_IMAGE_ID'])

    @contextmanager
    def locked(self):
        fd = os.open(self.root / 'lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'r+') as file:
            fcntl.flock(file, fcntl.LOCK_EX)
            yield

    def read(self):
        fd = os.open(self.root / 'state.json', os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd) as file: state = json.load(file)
        need(state['service'] == self.service and state['imageId'] == self.image_id, '控制狀態或映像已變')
        return state

    def write(self, state):
        fd, name = tempfile.mkstemp(prefix='.pending-', dir=self.root)
        try:
            with os.fdopen(fd, 'w') as file:
                json.dump(state, file, sort_keys=True); file.write('\n'); file.flush(); os.fsync(file.fileno())
            os.replace(name, self.root / 'state.json')
            fd = os.open(self.root, os.O_RDONLY)
            try: os.fsync(fd)
            finally: os.close(fd)
        finally:
            if os.path.exists(name): os.unlink(name)

    def initialize(self, ticket):
        need(sha(ticket), '批次不符')
        with self.locked():
            need(not (self.root / 'state.json').exists(), '不得重設既有工作狀態')
            self.write({'version': 1, 'service': self.service, 'imageId': self.image_id,
                        'ticket': ticket, 'paused': True, 'active': None, 'uncertain': [], 'history': []})

    def freeze(self, ticket):
        need(sha(ticket), '批次不符')
        with self.locked():
            state = self.read()
            need(not state['paused'] or state['ticket'] == ticket, '另一批次已停止接新工作')
            state.update(paused=True, ticket=ticket)
            self.write(state)

    def snapshot(self, ticket):
        with self.locked():
            state = self.read()
            need(state['ticket'] == ticket and state['paused'] is True, '排空批次不符或仍接收工作')
            return {'ticket': ticket, 'service': self.service, 'imageId': self.image_id,
                    'paused': True, 'activeWork': int(state['active'] is not None),
                    'uncertainWork': len(state['uncertain']), 'externalUncertaintyChecked': False}

    def resume(self, ticket, acceptance_hash, verify):
        need(sha(acceptance_hash), '缺少驗收證據')
        with self.locked():
            state = self.read()
            need(state['ticket'] == ticket and state['paused'] is True and
                 state['active'] is None and not state['uncertain'], '尚未安全排空或批次不符')
            need(verify(ticket, self.service, self.image_id, acceptance_hash) is True, '驗收未通過')
            state['history'].append({'event': 'resume', 'ticket': ticket, 'evidence': acceptance_hash})
            state['paused'] = False
            self.write(state)

    def switch_image(self, ticket, new_image_id, preflight_hash, verify):
        need(isinstance(new_image_id, str) and new_image_id.startswith('sha256:') and sha(new_image_id[7:])
             and sha(preflight_hash), '新映像或證據不符')
        with self.locked():
            state = self.read()
            need(state['ticket'] == ticket and state['paused'] and state['active'] is None and
                 not state['uncertain'], '更換映像前尚未排空')
            need(verify(ticket, self.service, new_image_id, preflight_hash) is True, '版本切換查核不符')
            state['history'].append({'event': 'switch-image', 'previous': state['imageId'],
                                     'next': new_image_id, 'ticket': ticket, 'evidence': preflight_hash})
            state['imageId'] = new_image_id
            self.write(state)
        # Old processes fail their next read. New process uses the new image ID.

    @contextmanager
    def cycle(self):
        token = None
        with self.locked():
            state = self.read()
            if not state['paused'] and state['active'] is None and not state['uncertain']:
                token = uuid.uuid4().hex
                state['active'] = token
                self.write(state)  # durable before invoking any existing business work
        if token is None:
            yield False
            return
        try:
            yield True
        except BaseException:
            with self.locked():
                state = self.read()
                need(state['active'] == token, '工作狀態已變')
                state['uncertain'].append(token)
                state.update(active=None, paused=True)
                self.write(state)
            raise
        else:
            with self.locked():
                state = self.read()
                need(state['active'] == token, '工作狀態已變')
                state['active'] = None
                self.write(state)

    # Deliberately no clear_uncertain, force unlock, TTL expiry or auto-resume.
    # Process death leaves active durable, requiring an explicit recovery review.
