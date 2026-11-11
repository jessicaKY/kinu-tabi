import copy
import json
import unittest
from unittest.mock import patch
from core import Stop
from cloud import CloudPublisher
from adapters import Adapters
from test_cloud import Memory, Fake, quota


class GeneralFake(Fake):
    def __init__(self):
        super().__init__(); self.main = 'a' * 40; self.advances = 0; self.bad_ci = False; self.lost = False
    def stage_source(self, source, ci, attempt, previous, deployment):
        if self.bad_ci: raise Stop('CI rejected')
        if self.main not in (source, previous) or self.current != deployment: raise Stop('drift')
        return self.main
    def advance_main(self, source):
        self.main = source; self.advances += 1
        if self.lost: raise TimeoutError('response lost')
    def discover_files(self, origin, source):
        return {'index.html': {'bytes': 8, 'sha256': 'e'*64}, 'new.js': {'bytes': 2, 'sha256': 'f'*64}}
    def inspect_cancelled_source(self, a): return self.main


class General(unittest.TestCase):
    def setUp(self):
        self.s = Memory(); self.a = GeneralFake(); self.cd = CloudPublisher(self.s, self.a, lambda: 1000)
        self.run = {'id': 10, 'attempt': 1, 'actor': 'jessicaKY'}
        self.req = dict(owner='github-10', sourceCommit='b'*40, deployment='dpl_'+'N'*24,
            ciRun=5, ciAttempt=1, files={'index.html': {'bytes': 0, 'sha256': '0'*64}}, routes=['/looks'], schema='0019_image_edits')
    def test_general_release_uses_new_inventory_and_preserves_single_lock(self):
        self.cd.reserve_source('b'*40, 5, self.run)
        with self.assertRaises(Stop): self.cd.reserve_source('c'*40, 6, self.run)
        result = self.cd.prepare(self.req, self.run, None, discover=True)
        self.assertIn('new.js', self.s.value['active']['request']['files'])
        ticket = result['ticketDigest']; self.cd.publish(ticket, dict(self.run,id=11)); self.cd.finish(ticket)
        self.assertEqual(self.a.advances,1); self.assertEqual(self.a.count,1)
        self.assertTrue(self.cd.finish(ticket)['alreadyCompleted'])
        self.assertEqual(self.s.value['published']['ciEvidence']['sourceCommit'],'b'*40)
        self.assertIn('1970-',self.s.value['published']['completedAtUTC'])
    def test_ci_failure_never_updates_main_and_retains_visible_reservation(self):
        self.a.bad_ci=True
        with self.assertRaises(Stop): self.cd.reserve_source('b'*40,5,self.run)
        self.assertEqual(self.a.advances,0)
        self.assertEqual(self.s.value['active']['phase'],'source-checking')
        self.cd.cancel_before_publish(); self.assertIsNone(self.s.value['active'])
    def test_lost_main_response_is_read_only_recovered(self):
        self.a.lost=True
        with self.assertRaises(TimeoutError): self.cd.reserve_source('b'*40,5,self.run)
        self.assertEqual(self.s.value['active']['phase'],'main-update-requested')
        self.cd.inspect_staging(); self.assertEqual(self.a.advances,1)
    def test_missing_or_wrong_reservation_rejected(self):
        with self.assertRaises(Stop): self.cd.prepare(self.req,self.run,None,discover=True)
        self.cd.reserve_source('c'*40,5,self.run)
        with self.assertRaises(Stop): self.cd.prepare(self.req,self.run,None,discover=True)
    def test_cancelled_source_can_be_followed_by_newer_candidate(self):
        self.cd.reserve_source('b'*40,5,self.run); self.cd.cancel_before_publish()
        self.cd.reserve_source('c'*40,6,self.run)
        self.assertEqual(self.s.value['active']['baseMain'],'b'*40)
    def test_bad_discovered_manifest_keeps_lock(self):
        self.cd.reserve_source('b'*40,5,self.run)
        self.a.discover_files=lambda *a: {'../escape': {'bytes': 1, 'sha256':'f'*64}}
        with self.assertRaises(Stop): self.cd.prepare(self.req,self.run,None,discover=True)
        self.assertEqual(self.s.value['active']['phase'],'checking')
    def test_stale_budget_never_reserves(self):
        q=quota(); q['checkedAt']=-9999
        with self.assertRaises(Stop): self.cd.reserve_source('b'*40,5,self.run,q)
        self.assertIsNone(self.s.value['active'])
    def test_manifest_source_binding_and_self_hash(self):
        a=Adapters('/unused',{},'/unused','/unused')
        m={'version':1,'sourceCommit':'b'*40,'files':{'index.html':{'bytes':1,'sha256':'e'*64}}}
        with patch.object(a,'asset',return_value=json.dumps(m).encode()):
            files=a.discover_files('https://kinu-tabi-test.vercel.app','b'*40)
            self.assertIn('assets/kinu-release-manifest.json',files)
            with self.assertRaises(Stop): a.discover_files('https://kinu-tabi-test.vercel.app','c'*40)
    def test_manifest_cannot_read_api_or_hidden_files(self):
        a=Adapters('/unused',{},'/unused','/unused')
        for name in ['api/health','.env','assets/.env']:
            m={'version':1,'sourceCommit':'b'*40,'files':{'index.html':{'bytes':1,'sha256':'e'*64},name:{'bytes':1,'sha256':'f'*64}}}
            with patch.object(a,'asset',return_value=json.dumps(m).encode()):
                with self.assertRaises(Stop): a.discover_files('https://kinu-tabi-test.vercel.app','b'*40)


if __name__ == '__main__': unittest.main()
