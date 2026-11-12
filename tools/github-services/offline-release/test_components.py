import ast
import copy
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import tarfile
import tempfile
import threading
import unittest
import quiescence
from common import Stop, digest
from evidence_store import EvidenceStore, canonical, receipt
from worker_fence import FileFence
from prepare_worker_patches import add_fence
import mcp_artifact as artifact


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.store = EvidenceStore(self.temp.name)
        self.record = receipt('ci', 'batch', 'a' * 40, 100, 'b' * 64, {'conclusion': 'success'})

    def test_round_trip_is_content_addressed_and_idempotent(self):
        key = self.store.put(self.record)
        self.assertEqual(key, self.store.put(self.record))
        self.assertEqual(self.store.get(key), self.record)
        self.assertEqual(self.store.verify(key, kind='ci', subject='batch', source_commit='a' * 40, now=101), self.record['facts'])

    def test_tamper_path_symlink_and_oversize_refused(self):
        key = self.store.put(self.record); path = Path(self.temp.name, key + '.json')
        path.write_text('{}')
        with self.assertRaises(Stop): self.store.get(key)
        with self.assertRaises(Stop): self.store.get('../escape')
        path.unlink(); path.symlink_to('/dev/null')
        with self.assertRaises(OSError): self.store.get(key)
        with self.assertRaises(Stop): self.store.put({'large': 'x' * 512001})

    def test_wrong_subject_source_kind_and_stale_refused(self):
        key = self.store.put(self.record)
        good = dict(kind='ci', subject='batch', source_commit='a' * 40, now=101)
        for field, value in [('kind', 'restore'), ('subject', 'other'), ('source_commit', 'c' * 40), ('now', 500)]:
            with self.assertRaises(Stop): self.store.verify(key, **dict(good, **{field: value}))


class WorkerFenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        os.chmod(self.temp.name, 0o700)
        self.f = FileFence(self.temp.name, 'try-on-worker', 'sha256:' + 'a' * 64)
        self.ticket, self.proof = 'b' * 64, 'c' * 64
        self.f.initialize(self.ticket)

    def resume(self): self.f.resume(self.ticket, self.proof, lambda *args: True)

    def test_default_paused_and_no_auto_resume_after_restart(self):
        with self.f.cycle() as allowed: self.assertFalse(allowed)
        restarted = FileFence(self.temp.name, 'try-on-worker', self.f.image_id)
        with restarted.cycle() as allowed: self.assertFalse(allowed)
        self.resume()
        with restarted.cycle() as allowed: self.assertTrue(allowed)

    def test_no_new_work_after_freeze_but_existing_work_can_finish(self):
        self.resume(); entered, finish = threading.Event(), threading.Event()
        def work():
            with self.f.cycle() as allowed:
                self.assertTrue(allowed); entered.set(); finish.wait(2)
        thread = threading.Thread(target=work); thread.start()
        self.assertTrue(entered.wait(2))
        self.f.freeze(self.ticket)
        self.assertEqual(self.f.snapshot(self.ticket)['activeWork'], 1)
        with self.f.cycle() as allowed: self.assertFalse(allowed)
        with self.assertRaises(ValueError): self.resume()
        finish.set(); thread.join(2); self.assertFalse(thread.is_alive())
        self.assertEqual(self.f.snapshot(self.ticket)['activeWork'], 0)
        with self.f.cycle() as allowed: self.assertFalse(allowed)

    def test_two_process_objects_cannot_claim_same_role(self):
        self.resume(); other = FileFence(self.temp.name, 'try-on-worker', self.f.image_id)
        with self.f.cycle() as first:
            self.assertTrue(first)
            with other.cycle() as second: self.assertFalse(second)

    def test_exception_persists_uncertainty_and_never_retries(self):
        self.resume()
        with self.assertRaises(RuntimeError):
            with self.f.cycle() as allowed:
                self.assertTrue(allowed); raise RuntimeError('synthetic interrupted work')
        self.assertEqual(self.f.snapshot(self.ticket)['uncertainWork'], 1)
        with self.f.cycle() as allowed: self.assertFalse(allowed)
        with self.assertRaises(ValueError): self.resume()

    def test_crash_record_survives_new_object_and_blocks_replace(self):
        # This is the durable state left after kill -9 before cycle's finally path.
        self.resume()
        with self.f.locked():
            state = self.f.read(); state['active'] = 'simulated-killed-process'; self.f.write(state)
        self.f.freeze(self.ticket)
        restarted = FileFence(self.temp.name, 'try-on-worker', self.f.image_id)
        self.assertEqual(restarted.snapshot(self.ticket)['activeWork'], 1)
        with self.assertRaises(ValueError): restarted.switch_image(self.ticket, 'sha256:' + 'd' * 64, self.proof, lambda *a: True)

    def test_false_acceptance_and_different_ticket_cannot_resume(self):
        with self.assertRaises(ValueError): self.f.resume(self.ticket, self.proof, lambda *a: False)
        with self.assertRaises(ValueError): self.f.resume('d' * 64, self.proof, lambda *a: True)
        with self.assertRaises(ValueError): self.f.freeze('d' * 64)
        with self.assertRaises(ValueError): self.f.initialize(self.ticket)

    def test_image_switch_invalidates_old_process_and_stays_paused(self):
        new = 'sha256:' + 'd' * 64
        self.f.switch_image(self.ticket, new, self.proof, lambda *a: True)
        with self.assertRaises(ValueError):
            with self.f.cycle(): pass
        updated = FileFence(self.temp.name, 'try-on-worker', new)
        with updated.cycle() as allowed: self.assertFalse(allowed)
        updated.resume(self.ticket, self.proof, lambda *a: True)
        with updated.cycle() as allowed: self.assertTrue(allowed)

    def test_missing_state_and_symlink_fail_closed(self):
        path = Path(self.temp.name, 'state.json'); path.unlink()
        with self.assertRaises(FileNotFoundError):
            with self.f.cycle(): pass
        path.symlink_to('/dev/null')
        with self.assertRaises(OSError):
            with self.f.cycle(): pass

    def test_patch_keeps_original_work_body_and_sleep_outside_gate(self):
        old = 'import time\ndef main():\n    while True:\n        do_existing_work()\n        time.sleep(30)\n'
        candidate = add_fence(old, 'hold-expiry'); tree = ast.parse(candidate)
        loop = next(n for n in ast.walk(tree) if isinstance(n, ast.While))
        self.assertIsInstance(loop.body[0], ast.With)
        self.assertEqual(ast.unparse(loop.body[0].body[-1]), 'do_existing_work()')
        self.assertEqual(ast.unparse(loop.body[-1]), 'time.sleep(30)')
        with self.assertRaises(Stop): add_fence('def main():\n    pass\n', 'hold-expiry')

    def test_real_child_exit_leaves_durable_active_record(self):
        self.resume()
        child = os.fork()
        if child == 0:
            with self.f.cycle() as allowed:
                os._exit(0 if allowed else 1)
        _, status = os.waitpid(child, 0)
        self.assertEqual(os.waitstatus_to_exitcode(status), 0)
        self.f.freeze(self.ticket)
        self.assertEqual(self.f.snapshot(self.ticket)['activeWork'], 1)
        with self.assertRaises(ValueError): self.resume()

    def test_quiescence_reads_only_counts_and_schema(self):
        sql = []
        def query(statement):
            sql.append(statement)
            return '0019_image_edits' if 'alembic_version' in statement else 0
        gate = {'ticket': self.ticket, 'checkedAt': 100, 'heldUntilAcceptance': True, 'reportSha256': self.proof}
        result, detail = quiescence.collect(self.f, self.ticket, query, 110, True, gate)
        self.assertEqual(result['uncertainWork'], 0)
        self.assertTrue(all(x.startswith('SELECT ') for x in sql)); self.assertFalse(detail['databaseWrites'])

    def test_unknown_external_outcome_or_failed_query_cannot_be_zero(self):
        gate = {'ticket': self.ticket, 'checkedAt': 100, 'heldUntilAcceptance': True, 'reportSha256': self.proof}
        for count in (1, None, False):
            def query(sql): return '0019_image_edits' if 'alembic_version' in sql else count
            with self.assertRaises(Stop): quiescence.collect(self.f, self.ticket, query, 110, True, gate)
        def failing(sql): raise OSError('database unavailable')
        with self.assertRaises(OSError): quiescence.collect(self.f, self.ticket, failing, 110, True, gate)

    def test_quiescence_requires_producer_fence_and_readonly_schema(self):
        gate = {'ticket': self.ticket, 'checkedAt': 100, 'heldUntilAcceptance': True, 'reportSha256': self.proof}
        with self.assertRaises(Stop): quiescence.collect(self.f, self.ticket, lambda _: 0, 110, False, gate)
        with self.assertRaises(Stop): quiescence.collect(self.f, self.ticket, lambda _: 'old_schema', 110, True, gate)
        query = lambda sql: '0019_image_edits' if 'alembic_version' in sql else 0
        with self.assertRaises(Stop): quiescence.collect(self.f, self.ticket, query, 200, True, gate)


def tar_bytes(files):
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode='w') as tar:
        for name, raw in files.items():
            info = tarfile.TarInfo(name); info.size = len(raw); tar.addfile(info, io.BytesIO(raw))
    return output.getvalue()


def oci_fixture(layer_files=None, arch='amd64', extra=False, broken_diff=False):
    layer = tar_bytes(layer_files or {'app/code.py': b'print("synthetic")'})
    compressed = gzip.compress(layer, mtime=0)
    config = canonical({'architecture': arch, 'os': 'linux', 'config': {'Env': []},
                        'rootfs': {'type': 'layers', 'diff_ids': ['sha256:' + ('0' * 64 if broken_diff else hashlib.sha256(layer).hexdigest())]}})
    files = {'oci-layout': canonical({'imageLayoutVersion': '1.0.0'})}
    def descriptor(raw, kind):
        h = hashlib.sha256(raw).hexdigest(); files['blobs/sha256/' + h] = raw
        return {'digest': 'sha256:' + h, 'size': len(raw), 'mediaType': kind}
    manifest = canonical({'schemaVersion': 2, 'mediaType': artifact.MANIFEST,
                          'config': descriptor(config, artifact.CONFIG),
                          'layers': [descriptor(compressed, artifact.LAYER + '+gzip')]})
    files['index.json'] = canonical({'schemaVersion': 2, 'manifests': [descriptor(manifest, artifact.MANIFEST)]})
    if extra: files['unreviewed'] = b'synthetic private data'
    return files, manifest


class ArtifactTests(unittest.TestCase):
    def inspect(self, files):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d, 'image.tar'); path.write_bytes(tar_bytes(files))
            return artifact.inspect_oci(path)

    def test_digest_chain_and_diff_id_verified_but_not_restore(self):
        files, manifest = oci_fixture(); report = self.inspect(files)
        self.assertTrue(report['integrityVerified'])
        self.assertEqual(report['manifestDigest'], 'sha256:' + hashlib.sha256(manifest).hexdigest())
        self.assertFalse(report['sensitiveReviewPassed']); self.assertFalse(report['restoreVerified'])
        self.assertFalse(report['offHostVerified'])

    def test_corruption_missing_blob_and_bad_diff_rejected(self):
        for change in ('corrupt', 'missing', 'diff'):
            files, _ = oci_fixture(broken_diff=change == 'diff')
            key = next(k for k in files if k.startswith('blobs'))
            if change == 'corrupt': files[key] = b'corrupted'
            if change == 'missing': files.pop(key)
            with self.assertRaises((Stop, KeyError)): self.inspect(files)

    def test_wrong_arch_extra_files_and_traversal_refused(self):
        for args in ({'arch': 'arm64'}, {'extra': True}, {'layer_files': {'../escape': b'x'}}):
            files, _ = oci_fixture(**args)
            with self.assertRaises(Stop): self.inspect(files)

    def test_deleted_secret_still_reported_without_secret_bytes(self):
        files, _ = oci_fixture({'app/.env': b'password=synthetic-private-value', 'app/.wh..env': b''})
        report = self.inspect(files)
        self.assertTrue(report['findings'])
        self.assertNotIn('synthetic-private-value', json.dumps(report))
        self.assertNotIn('app/.env', json.dumps(report))

    def test_copy_requires_exact_archive_review_and_preserves_digest(self):
        files, manifest = oci_fixture(); report = self.inspect(files)
        review = {'archiveSha256': report['archiveSha256'], 'sensitiveReviewPassed': True,
                  'destinationApproved': True, 'quotaApproved': True}
        with tempfile.TemporaryDirectory() as d:
            path = Path(d, 'image.tar'); path.write_bytes(tar_bytes(files))
            with self.assertRaises(Stop): artifact.copy_preview(report, 'a' * 40, path, {})
            preview = artifact.copy_preview(report, 'a' * 40, path, review)
            self.assertIn('--preserve-digests', preview['argv']); self.assertFalse(preview['executed'])
            path.write_bytes(b'changed after review')
            with self.assertRaises(Stop): artifact.copy_preview(report, 'a' * 40, path, review)
        self.assertTrue(artifact.verify_remote_manifest(report, manifest)['manifestMatched'])
        with self.assertRaises(Stop): artifact.verify_remote_manifest(report, b'{}')

    def test_build_preview_has_no_push_or_builder_creation(self):
        plan = artifact.build_preview({'sourceCommit': 'a' * 40, 'contextSha256': 'b' * 64}, '/tmp/build')
        self.assertIn('linux/amd64', plan['argv']); self.assertNotIn('--push', plan['argv'])
        self.assertFalse(plan['createsBuilder']); self.assertFalse(plan['executed'])


if __name__ == '__main__': unittest.main()
