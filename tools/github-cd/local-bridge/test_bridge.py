import base64
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import refresh_local

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('tested_guard',ROOT/'ops/release_guard.py')
guard=importlib.util.module_from_spec(spec);spec.loader.exec_module(guard)

class Bridge(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.directory=self.root/'.kinu-release';self.directory.mkdir()
        (self.directory/'published.json').write_text(json.dumps({'repository':'local-repo','sourceCommit':'a'*40}))
        (self.directory/'github-authority.json').write_text(json.dumps(dict(refresh_local.FIXED,version=1)))
    def test_cloud_mode_disables_all_local_write_commands_even_with_alt_directory(self):
        with patch.object(guard,'ROOT',self.root):
            g=guard.ReleaseGuard(self.root/'other-state')
            for action,args in [(g.acquire,('owner','a'*40)),(g.mark_started,('owner',)),(g.release,('owner',)),
                                (g.complete,('owner','report','manifest'))]:
                with self.assertRaises(guard.GuardError):action(*args)
    def test_refresh_uses_remote_version_and_preserves_local_checkout(self):
        state=dict(authority='github',enabled=True,macPublisherEnabled=False,history=[],active={'phase':'prepared'},
                   published={'repository':'remote-path','sourceCommit':'b'*40})
        payload=dict(type='file',path=refresh_local.FIXED['path'],encoding='base64',sha='c'*40,
                     content=base64.b64encode(json.dumps(state).encode()).decode())
        with patch('refresh_local.subprocess.run',return_value=subprocess.CompletedProcess([],0,json.dumps(payload),'')):
            result=refresh_local.refresh(self.directory,guard.atomic_json)
        self.assertEqual(result['sourceCommit'],'b'*40);self.assertEqual(result['repository'],'local-repo')
        self.assertTrue(result['cloudPublicationLocked'])
    def test_failed_refresh_never_overwrites_snapshot(self):
        original=(self.directory/'published.json').read_bytes()
        with patch('refresh_local.subprocess.run',return_value=subprocess.CompletedProcess([],1,'','bad')),self.assertRaises(ValueError):
            refresh_local.refresh(self.directory,guard.atomic_json)
        self.assertEqual((self.directory/'published.json').read_bytes(),original)
    def test_absent_flag_preserves_local_flow(self):
        (self.directory/'github-authority.json').unlink()
        with patch('refresh_local.subprocess.run') as call:
            self.assertIsNone(refresh_local.refresh(self.directory,guard.atomic_json));call.assert_not_called()

if __name__=='__main__':unittest.main()
