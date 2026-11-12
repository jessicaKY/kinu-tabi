import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from common import Stop
import lfs_transport as lfs


class LFSTests(unittest.TestCase):
    def setUp(self):
        self.raw=b'reviewed-image-archive'
        self.oid=hashlib.sha256(self.raw).hexdigest()
        self.size=len(self.raw)
        self.url='https://github-cloud.s3.amazonaws.com/alambic/'+self.oid+'?signed=yes'

    def test_download_does_not_forward_repo_token(self):
        calls=[]
        def send(url,method,headers,**kw):
            calls.append((url,method,headers,kw))
            if url==lfs.BATCH:
                return json.dumps({'objects':[{'oid':self.oid,'size':self.size,'actions':{'download':{'href':self.url}}}]}).encode()
            self.assertNotIn('Authorization',headers)
            self.assertEqual(kw['expected_hash'],self.oid)
            return {'downloadVerified':True}
        client=lfs.LFS({'Authorization':'Basic test-repo-credential'},send)
        self.assertTrue(client.download(self.oid,self.size,'not-written')['downloadVerified'])
        self.assertEqual(len(calls),2)

    def test_external_origin_rejected_before_send(self):
        for url in ['http://github-cloud.s3.amazonaws.com/a','https://evil.example/x',
                    'https://github-cloud.s3.amazonaws.com.evil.example/a',
                    'https://user:password@github-cloud.s3.amazonaws.com/a','https://127.0.0.1/a']:
            with self.subTest(url=url),self.assertRaises(Stop):lfs.valid_url(url)

    def test_ssh_deploy_key_headers_stay_on_repository_api(self):
        def send(url,method,headers,**kw):
            if url==lfs.SSH_BASE+'/objects/batch':
                self.assertEqual(headers['Github-Deploy-Key'],'test-key-id')
                return json.dumps({'objects':[{'oid':self.oid,'size':self.size,'actions':{
                    'download':{'href':self.url}}}]}).encode()
            self.assertEqual(headers,{})
            return {'downloadVerified':True}
        headers={'Authorization':'RemoteAuth test','Github-Deploy-Key':'test-key-id'}
        self.assertTrue(lfs.LFS(headers,send,base=lfs.SSH_BASE).download(self.oid,self.size,'unused')['downloadVerified'])
        with self.assertRaises(Stop):lfs.LFS(headers,send)

    def test_cross_repo_api_rejected(self):
        with self.assertRaises(Stop):lfs.valid_url('https://github.com/other/repo.git/info/lfs/verify',api=True)

    def test_wrong_object_and_server_error_rejected(self):
        for obj in [{'oid':'a'*64,'size':self.size},{'oid':self.oid,'size':self.size,'error':{'code':404}}]:
            client=lfs.LFS({'Authorization':'Basic test'},lambda *a,**kw:json.dumps({'objects':[obj]}).encode())
            with self.assertRaises(Stop):client.batch('download',self.oid,self.size)

    def test_upload_intent_precedes_one_put(self):
        events=[]
        def send(url,method,headers,**kw):
            events.append(method)
            if url==lfs.BATCH:
                return json.dumps({'objects':[{'oid':self.oid,'size':self.size,'actions':{'upload':{'href':self.url}}}]}).encode()
            self.assertEqual(kw['payload'].read(),self.raw)
            self.assertNotIn('Authorization',headers)
            return b''
        with tempfile.TemporaryDirectory() as directory:
            p=Path(directory)/'image';p.write_bytes(self.raw)
            lfs.LFS({'Authorization':'Basic test'},send).upload(p,self.oid,self.size,lambda x:events.append(x['phase']))
        self.assertEqual(events,['lfs-upload-requested','POST','PUT','lfs-payload-acknowledged','lfs-upload-acknowledged'])

    def test_verify_uses_only_action_token_across_canonical_origins(self):
        def send(url,method,headers,**kw):
            if url==lfs.BATCH:
                return json.dumps({'objects':[{'oid':self.oid,'size':self.size,'actions':{
                    'verify':{'href':lfs.SSH_BASE+'/objects/'+self.oid+'/verify',
                              'header':{'Authorization':'RemoteAuth action-token'}}}}]}).encode()
            self.assertEqual(headers['Authorization'],'RemoteAuth action-token')
            self.assertTrue(kw['api'])
            return b''
        with tempfile.TemporaryDirectory() as directory:
            p=Path(directory)/'image';p.write_bytes(self.raw)
            lfs.LFS({'Authorization':'Basic repository-token'},send).upload(p,self.oid,self.size,lambda x:None)

    def test_upload_failure_not_retried(self):
        events=[]
        def send(*args,**kw):events.append('send');raise OSError('response lost')
        with tempfile.TemporaryDirectory() as directory:
            p=Path(directory)/'image';p.write_bytes(self.raw)
            with self.assertRaises(OSError):
                lfs.LFS({'Authorization':'Basic test'},send).upload(p,self.oid,self.size,lambda x:events.append(x['phase']))
        self.assertEqual(events,['lfs-upload-requested','send'])

    def test_changed_file_blocks_before_network(self):
        with tempfile.TemporaryDirectory() as directory:
            p=Path(directory)/'image';p.write_bytes(b'x'*self.size)
            with self.assertRaises(Stop):
                lfs.LFS({'Authorization':'Basic test'},lambda *a,**kw:self.fail()).upload(p,self.oid,self.size,lambda x:self.fail())

    def test_pointer_exact_and_bounded(self):
        self.assertIn('oid sha256:'+self.oid,lfs.pointer(self.oid,self.size))
        with self.assertRaises(Stop):lfs.pointer(self.oid,lfs.MAX_BYTES+1)


if __name__=='__main__':unittest.main()
