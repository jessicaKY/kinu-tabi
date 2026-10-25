"""Offline checks for the release verifier; no production or product requests."""
import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import threading
import time
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('four_entries', Path(__file__).resolve().parents[1] / 'tools/verify_four_frontend_entries.py')
verifier = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verifier)
HTML = b'<html>pinned</html>'
JS = b'pinned-js'
def meta(value):
    return {'bytes': len(value), 'sha256': hashlib.sha256(value).hexdigest()}
MANIFEST = {'sourceCommit': 'a' * 40, 'files': {'index.html': meta(HTML), 'assets/app.js': meta(JS)}}


def response(url, **kwargs):
    if url.endswith('/api/health'):
        return io.BytesIO(json.dumps({'data': {'schemaVersion': '0019_image_edits'}}).encode())
    return io.BytesIO(JS if url.endswith('.js') else HTML)


class VerifierTests(unittest.TestCase):
    def test_full_report_and_affected_routes(self):
        with patch.object(verifier, 'urlopen', side_effect=response) as get, contextlib.redirect_stdout(io.StringIO()):
            result = verifier.verify(MANIFEST, ['/account'])
        self.assertTrue(result['passed'])
        self.assertEqual(get.call_count, 4 * (2 + 2 + 1))
        self.assertEqual(len(result['entries']), 4)
        for entry in result['entries']:
            self.assertEqual(entry['buildFilesMatched'], 2)
            self.assertTrue(entry['looksRouteMatched'])
            self.assertTrue(entry['routesMatched']['/account'])

    def test_failures_do_not_hide_other_origins(self):
        def bad(url, **kwargs):
            if url == verifier.ORIGINS[0] + '/assets/app.js':
                return io.BytesIO(b'bad')
            if url == verifier.ORIGINS[1] + '/api/health':
                raise TimeoutError('fixture timeout')
            if url == verifier.ORIGINS[2] + '/account':
                return io.BytesIO(b'wrong route')
            return response(url)
        with patch.object(verifier, 'urlopen', side_effect=bad), contextlib.redirect_stdout(io.StringIO()):
            result = verifier.verify(MANIFEST, ['/account'])
        self.assertFalse(result['passed'])
        self.assertEqual(len(result['failures']), 3)
        self.assertEqual(result['entries'][0]['buildFilesMatched'], 1)
        self.assertIsNone(result['entries'][1]['schema'])
        self.assertFalse(result['entries'][2]['routesMatched']['/account'])
        self.assertTrue(result['entries'][3]['looksRouteMatched'])

    def test_blocked_first_file_does_not_block_queue_or_reporting(self):
        release = threading.Event()
        started = threading.Event()
        lock = threading.Lock()
        active = peak = 0
        output = io.StringIO()
        errors = []
        def delayed(url, **kwargs):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            try:
                if url == verifier.ORIGINS[0] + '/index.html':
                    started.set()
                    if not release.wait(3):
                        raise TimeoutError('test did not release first file')
                return response(url)
            finally:
                with lock:
                    active -= 1
        def run():
            try:
                verifier.verify(MANIFEST, ['/account'], workers=2)
            except Exception as error:
                errors.append(error)
        with patch.object(verifier, 'urlopen', side_effect=delayed), contextlib.redirect_stdout(output):
            worker = threading.Thread(target=run)
            worker.start()
            try:
                self.assertTrue(started.wait(1))
                deadline = time.monotonic() + 2
                while verifier.ORIGINS[-1] not in output.getvalue() and time.monotonic() < deadline:
                    time.sleep(.005)
                self.assertIn(verifier.ORIGINS[-1], output.getvalue())
                self.assertTrue(worker.is_alive(), 'first file must still be blocked')
            finally:
                release.set()
                worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertFalse(errors)
        self.assertEqual(peak, 2)


if __name__ == '__main__':
    unittest.main()
