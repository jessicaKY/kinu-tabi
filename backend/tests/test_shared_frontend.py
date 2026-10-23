"""Only the new routing configuration is exercised; no business flow calls."""
import importlib.util
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('shared_host', ROOT / 'kinu-tabi-backend/deploy/aws/share-frontend-host.py')
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)


class SharedFrontendTests(unittest.TestCase):
    def test_api_and_tls_unchanged(self):
        source = (ROOT / 'kinu-tabi-backend/deploy/aws/nginx.conf.template').read_text()
        source = source.replace(host.NEW, host.OLD)
        revised = host.patch(source)
        self.assertEqual(source.split('    location /assets/')[0], revised.split(host.NEW)[0])
        self.assertIn('return 307 https://www.jessicakylin.com$request_uri;', revised)
        self.assertNotIn('try_files $uri', revised)

    def test_unsupported_config_is_rejected(self):
        with self.assertRaises(RuntimeError):
            host.patch('location / { proxy_pass http://other; }')

    def test_local_redirect_preserves_path_query_and_ignores_host(self):
        module = (ROOT / 'kinu-tabi-backend/tools/shared_frontend_proxy.mjs').as_uri()
        script = '''
import assert from 'node:assert/strict';
import { createServer } from MODULE;
const server=createServer();
await new Promise(resolve => server.listen(0,'127.0.0.1',resolve));
try {
 const response=await fetch(`http://127.0.0.1:${server.address().port}/booking?plan=plan-classic&role=FEMALE`, {redirect:'manual',headers:{Host:'evil.invalid'}});
 assert.equal(response.status,307);
 assert.equal(response.headers.get('location'),'https://www.jessicakylin.com/booking?plan=plan-classic&role=FEMALE');
 assert.equal(response.headers.get('cache-control'),'no-store');
} finally { await new Promise(resolve => server.close(resolve)); }
'''.replace('MODULE', repr(module))
        subprocess.run(['node', '--input-type=module', '-e', script], check=True, timeout=15)


if __name__ == '__main__':
    unittest.main()
