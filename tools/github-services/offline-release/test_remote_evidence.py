import base64
import copy
import unittest
from common import Stop,digest
from evidence_store import receipt
from remote_evidence import RemoteEvidenceStore,MissingEvidence,EvidenceWriteUnconfirmed
from shared_store import PREFIX,blob_sha


class API:
    def __init__(self):self.files={};self.writes=0;self.lose=False
    def __call__(self,method,path,body):
        name=path.removeprefix(PREFIX+'contents/').split('?')[0]
        if method=='GET':
            if name not in self.files:raise MissingEvidence()
            raw=self.files[name]
            return {'path':name,'type':'file','encoding':'base64','content':base64.b64encode(raw).decode(),'sha':blob_sha(raw)}
        assert method=='PUT' and body['branch']=='cd/state' and 'sha' not in body and name not in self.files
        self.writes+=1;self.files[name]=base64.b64decode(body['content'])
        if self.lose:raise TimeoutError('response lost')
        return {'content':{'path':name,'sha':blob_sha(self.files[name])},'commit':{'sha':'1'*40}}


class Tests(unittest.TestCase):
    def record(self):
        return receipt('operation','a'*64,'b'*40,100,'c'*64,{'ticket':'d'*64,'resultId':'fixed-id',
            'identity':{'imageId':'sha256:'+'e'*64},'configurationSha256':'f'*64,'passed':True})

    def test_new_runner_can_read_same_receipt_and_duplicate_put_never_writes(self):
        api=API();s=RemoteEvidenceStore(api);r=self.record();key=s.put(r)
        next_runner=RemoteEvidenceStore(api)
        self.assertEqual(next_runner.verify(key,kind='operation',subject=r['subject'],source_commit=r['sourceCommit'],now=110),r['facts'])
        self.assertEqual(next_runner.put(r),key);self.assertEqual(api.writes,1)

    def test_response_loss_recovers_by_readback_without_repeating_write(self):
        api=API();api.lose=True;r=self.record()
        with self.assertRaises(TimeoutError):RemoteEvidenceStore(api).put(r)
        self.assertEqual(RemoteEvidenceStore(api).put(r),digest(r));self.assertEqual(api.writes,1)

    def test_altered_receipt_is_not_trusted(self):
        api=API();s=RemoteEvidenceStore(api);key=s.put(self.record());path=s.path(key)
        api.files[path]=api.files[path].replace(b'fixed-id',b'other-id')
        with self.assertRaises(Stop):s.get(key)

    def test_raw_settings_and_unknown_top_level_fields_never_transmitted(self):
        for section in ('facts','root'):
            api=API();r=self.record()
            (r['facts'] if section=='facts' else r)['rawTemplate']={'secret':'synthetic'}
            with self.assertRaises(Stop):RemoteEvidenceStore(api).put(r)
            self.assertEqual(api.writes,0)

    def test_partial_worker_receipt_survives_remote_roundtrip(self):
        from legacy_idle import ROLES
        for count in range(1,5):
            api=API();s=RemoteEvidenceStore(api);r=self.record()
            r['facts']['identity']={'images':{k:'sha256:'+'e'*64 for k in list(ROLES)[:count]}}
            key=s.put(r)
            self.assertEqual(RemoteEvidenceStore(api).get(key),r)

    def test_empty_unknown_and_invalid_worker_receipts_are_rejected_before_write(self):
        for images in ({},{'unknown':'sha256:'+'e'*64},{'lifecycle-worker':'bad'}):
            api=API();r=self.record();r['facts']['identity']={'images':images}
            with self.assertRaises(Stop):RemoteEvidenceStore(api).put(r)
            self.assertEqual(api.writes,0)

class CommitReadbackTests(unittest.TestCase):
    record=Tests.record
    def test_stale_branch_after_write_uses_acknowledged_commit(self):
        api=API();original=api.__call__;reads=[]
        def transport(method,path,body):
            if method=='GET':
                reads.append(path)
                if api.writes and path.endswith('ref=cd%2Fstate'):
                    raise MissingEvidence()
            return original(method,path,body)
        store=RemoteEvidenceStore(transport);record=self.record()
        key=store.put(record)
        self.assertEqual(store.get(key),record)
        self.assertEqual(api.writes,1)
        self.assertTrue(all(p.endswith('ref='+'1'*40) for p in reads[1:]))

    def test_unconfirmed_commit_keeps_single_write_and_never_retries(self):
        for failure in ('missing','timeout','corrupt','no-commit'):
            with self.subTest(failure=failure):
                api=API();original=api.__call__
                def transport(method,path,body):
                    if method=='GET' and api.writes:
                        if failure=='missing':raise MissingEvidence()
                        if failure=='timeout':raise TimeoutError('synthetic response detail')
                    response=original(method,path,body)
                    if method=='PUT' and failure=='no-commit':response.pop('commit')
                    if method=='GET' and api.writes and failure=='corrupt':response['sha']='0'*40
                    return response
                with self.assertRaises(EvidenceWriteUnconfirmed):
                    RemoteEvidenceStore(transport).put(self.record())
                self.assertEqual(api.writes,1)

    def test_write_conflict_is_never_retried(self):
        calls=[]
        def transport(method,path,body):
            calls.append(method)
            if method=='GET':raise MissingEvidence()
            raise Stop('synthetic conflict')
        with self.assertRaises(Stop):RemoteEvidenceStore(transport).put(self.record())
        self.assertEqual(calls,['GET','PUT'])


if __name__=='__main__':unittest.main()
