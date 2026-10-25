"""Regression coverage for guarded security-header publication."""
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('headers_release', ROOT/'deploy/aws/fix-api-security-headers-host.py')
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)

class HeaderTests(unittest.TestCase):
    def setUp(self):
        self.before=(ROOT.parent/'output/step7-security-2026-10-23/nginx.conf.template.before').read_text()

    def test_restores_headers_to_both_api_locations(self):
        after=release.patch_headers(self.before)
        for marker in ('location /api/try-on/uploads/ {', 'location /api/ {'):
            block=after.split(marker,1)[1].split('    location ',1)[0]
            for header in ('X-Content-Type-Options nosniff always;', 'Referrer-Policy strict-origin-when-cross-origin always;', 'Cache-Control no-store always;'):
                self.assertIn('add_header '+header,block)
        self.assertEqual(after,(ROOT/'deploy/aws/nginx.conf.template').read_text())

    def test_only_adds_headers(self):
        after=release.patch_headers(self.before)
        added='\n        add_header X-Content-Type-Options nosniff always;\n        add_header Referrer-Policy strict-origin-when-cross-origin always;'
        self.assertEqual(after.replace(added,''),self.before)

    def test_rejects_drift_and_repeat(self):
        for changed in (self.before.replace('add_header Cache-Control no-store always;','',1),release.patch_headers(self.before)):
            with self.assertRaises(AssertionError):
                release.patch_headers(changed)

if __name__ == '__main__':
    unittest.main()
