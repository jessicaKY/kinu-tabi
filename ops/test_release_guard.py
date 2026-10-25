"""Filesystem race/ownership/evidence checks. No network or running services."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest
from release_guard import ReleaseGuard, GuardError, atomic_json

SHA = '322ff1e1e50473240802e3efd764dc3bea523d59'
ORIGINS = ['https://www.jessicakylin.com','https://kinu-tabi.vercel.app','https://43.213.13.28','http://127.0.0.1:5173']


class ReleaseGuardTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.guard = ReleaseGuard(self.root/'state')
        atomic_json(self.guard.published, {'sourceCommit': SHA, 'origins': ORIGINS,
            'repository': str(Path(__file__).resolve().parents[1]/'kinu-tabi-release'),
            'branch':'deploy/react-20261023'})
        self.manifest = self.root/'manifest.json'
        atomic_json(self.manifest, {'sourceCommit':SHA,'files':{'index.html':{'sha256':'fixture'}}})

    def tearDown(self):
        self.temporary.cleanup()

    def report(self, **changes):
        value = {'passed':True,'sourceCommit':SHA,'checkedAtUTC':datetime.now(timezone.utc).isoformat(),
                 'entries':[{'origin':o,'buildFilesMatched':1,'looksRouteMatched':True} for o in ORIGINS]}
        value.update(changes)
        path = self.root/'report.json'
        atomic_json(path,value)
        return path

    def test_only_one_concurrent_publisher_acquires_lock(self):
        def acquire(owner):
            try:
                self.guard.acquire(owner,SHA)
                return owner
            except GuardError:
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(acquire, ['conversation-a','conversation-b']))
        self.assertEqual(sum(v is not None for v in results),1)
        winner=next(v for v in results if v)
        with self.assertRaises(GuardError):
            self.guard.release('outsider')
        self.guard.release(winner)

    def test_stale_or_wrong_commit_report_keeps_lock_and_state(self):
        self.guard.acquire('a',SHA)
        for change in [{'sourceCommit':'0'*40},
                       {'checkedAtUTC':(datetime.now(timezone.utc)-timedelta(days=1)).isoformat()}]:
            with self.assertRaises(GuardError):
                self.guard.complete('a',self.report(**change),self.manifest)
        self.assertTrue(self.guard.lock.exists())
        self.assertEqual(self.guard.state()['sourceCommit'],SHA)

    def test_missing_or_duplicate_entry_cannot_complete(self):
        self.guard.acquire('a',SHA)
        path=self.report()
        value=json.loads(path.read_text())
        for entries in [value['entries'][:3], [value['entries'][0]]*4]:
            atomic_json(path,{**value,'entries':entries})
            with self.assertRaises(GuardError):
                self.guard.complete('a',path,self.manifest)

    def test_unverified_asset_count_cannot_complete(self):
        self.guard.acquire('a',SHA)
        path=self.report()
        value=json.loads(path.read_text())
        value['entries'][1]['buildFilesMatched']=0
        atomic_json(path,value)
        with self.assertRaises(GuardError):
            self.guard.complete('a',path,self.manifest)

    def test_success_updates_history_then_releases_lock(self):
        self.guard.acquire('a',SHA)
        self.guard.mark_started('a')
        result=self.guard.complete('a',self.report(),self.manifest)
        self.assertTrue(result['completed'])
        self.assertFalse(self.guard.lock.exists())
        self.assertEqual(self.guard.state()['publicationOwner'],'a')
        self.assertEqual(len(list((self.guard.directory/'history').glob('*.json'))),1)

    def test_incomplete_publication_blocks_next_normal_publisher(self):
        self.guard.acquire('a',SHA)
        self.guard.mark_started('a')
        self.guard.release('a')
        self.assertTrue(self.guard.state()['recoveryRequired'])
        with self.assertRaises(GuardError):
            self.guard.acquire('b',SHA)
        self.guard.acquire('b',SHA,recovery=True)
        self.guard.complete('b',self.report(),self.manifest)
        self.assertFalse(self.guard.state()['recoveryRequired'])

    def test_abandoned_preparation_does_not_claim_live_changes(self):
        before=self.guard.state()
        self.guard.acquire('a',SHA)
        self.guard.release('a')
        self.assertEqual(self.guard.state(),before)


if __name__=='__main__':
    unittest.main()
