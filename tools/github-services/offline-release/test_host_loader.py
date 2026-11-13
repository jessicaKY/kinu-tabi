import hashlib
import importlib.util
import unittest
from unittest.mock import patch
import host_loader as h

class Tests(unittest.TestCase):
    def fixture(self):
        sources={n:b'VALUE=42\n' for n in h.MODULES}
        return {'version':1,'entrypoint':'service_executor',
            'modules':{n:hashlib.sha256(s).hexdigest() for n,s in sources.items()}},sources

    def test_changed_source_unknown_module_and_entrypoint_rejected(self):
        m,s=self.fixture();h.verify_package(m,s)
        s['worker_executor']=b'VALUE=43\n'
        with self.assertRaises(ValueError):h.verify_package(m,s)
        m,s=self.fixture();s['unreviewed']=b'VALUE=1\n'
        with self.assertRaises(ValueError):h.verify_package(m,s)
        m,s=self.fixture();m['entrypoint']='arbitrary_shell'
        with self.assertRaises(ValueError):h.verify_package(m,s)

    def test_import_uses_verified_bytes_not_disk_or_pyc(self):
        m,s=self.fixture();h.verify_package(m,s)
        from pathlib import Path
        loader=h.VerifiedSources(s,Path('/not-accessed'))
        spec=loader.find_spec('worker_executor');module=importlib.util.module_from_spec(spec)
        with patch('builtins.open',side_effect=AssertionError('No disk import')):
            loader.exec_module(module)
        self.assertEqual(module.VALUE,42)
        self.assertIsNone(loader.find_spec('unreviewed'))

    def test_missing_activation_refuses_before_worker_import(self):
        with patch.object(h.os,'geteuid',return_value=1000),patch.object(h,'protected') as read:
            self.assertEqual(h.main(),1)
        read.assert_not_called()

if __name__=='__main__':unittest.main()
