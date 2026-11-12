"""Content-addressed evidence, read by exact reviewed hash, never by user paths.

The directory must be owned by the trusted collector in production. A content hash
proves integrity, not provenance: this library does not grant trust to uploaded JSON.
"""
import hashlib
import json
import os
from pathlib import Path
import tempfile
from common import need, digest, sha, exact, fresh


def canonical(value):
    return (json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False) + '\n').encode()


class EvidenceStore:
    def __init__(self, directory):
        self.root = Path(directory)
        need(self.root.is_dir() and not self.root.is_symlink(), '證據目錄不符')

    def put(self, record):
        raw = canonical(record)
        need(len(raw) <= 512000, '證據過大')
        key = hashlib.sha256(raw).hexdigest()
        path = self.root / (key + '.json')
        if path.exists():
            self.get(key)
            return key
        fd, temporary = tempfile.mkstemp(prefix='.pending-', dir=self.root)
        try:
            with os.fdopen(fd, 'wb') as file:
                file.write(raw); file.flush(); os.fsync(file.fileno())
            # link is atomic and refuses overwrite, including concurrent writers.
            try: os.link(temporary, path, follow_symlinks=False)
            except FileExistsError: self.get(key)
            fd = os.open(self.root, os.O_RDONLY)
            try: os.fsync(fd)
            finally: os.close(fd)
        finally:
            os.unlink(temporary)
        return key

    def get(self, key):
        need(sha(key), '證據指紋不符')
        fd = os.open(self.root / (key + '.json'), os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, 'rb') as file:
            raw = file.read(512001)
        need(len(raw) <= 512000 and hashlib.sha256(raw).hexdigest() == key, '證據遭修改或過大')
        value = json.loads(raw)
        need(canonical(value) == raw, '證據格式不符')
        return value

    def verify(self, key, *, kind, subject, source_commit, now, since=0, max_age=300):
        record = self.get(key)
        exact(record, 'version kind subject sourceCommit checkedAt collectorSha256 facts')
        need(record['version'] == 1 and record['kind'] == kind and record['subject'] == subject and
             record['sourceCommit'] == source_commit and sha(record['collectorSha256']), '證據來源／版本／用途不符')
        fresh(record['checkedAt'], now, max_age)
        need(record['checkedAt'] >= since, '證據早於本次操作')
        return record['facts']


def receipt(kind, subject, source_commit, checked_at, collector_hash, facts):
    need(sha(source_commit, 40) and sha(collector_hash), '收集器或來源不符')
    return {'version': 1, 'kind': kind, 'subject': subject, 'sourceCommit': source_commit,
            'checkedAt': checked_at, 'collectorSha256': collector_hash, 'facts': facts}
