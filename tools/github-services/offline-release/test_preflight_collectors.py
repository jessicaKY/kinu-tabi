import base64,copy,json,unittest
from unittest.mock import Mock
from common import Stop
from shared_store import blob_sha
from preflight_collectors import collect_quota,file_json

class Tests(unittest.TestCase):
    def quota(self):return {'checkedAt':100,'computeUsedUSD':0.5,'computeLimitUSD':12,'noPaidOverage':True}
    def capacity(self):return {'checkedAt':100,'actionsStoredBytes':341094264,'actionsReserveBytes':10000000,
        'lfsStoredBytes':330000000,'lfsDownloadBytes':660000000,'registryStoredBytes':86497632,
        'registryAdditionalBytes':58965504,'zeroPaidOverageBudget':True}
    def test_current_bounded_capacity_is_valid(self):
        self.assertTrue(collect_quota(self.quota(),self.capacity(),101)['withinBudget'])
    def test_unknown_stale_paid_and_over_limit_capacity_refused(self):
        for field,value in [('checkedAt',-4000),('zeroPaidOverageBudget',False),
                            ('actionsStoredBytes',400000000),('lfsStoredBytes',8000000000),
                            ('lfsDownloadBytes',8000000000),('registryStoredBytes',400000000),
                            ('registryStoredBytes',None),('actionsReserveBytes',0)]:
            cap=self.capacity();cap[field]=value
            with self.subTest(field=field),self.assertRaises(Stop):collect_quota(self.quota(),cap,101)
    def test_manifest_requires_both_content_and_git_blob_hash(self):
        import hashlib
        raw=b'{"review":"synthetic"}\n';path='artifacts/manifest.json'
        response={'path':path,'type':'file','encoding':'base64','content':base64.b64encode(raw).decode(),'sha':blob_sha(raw)}
        api=Mock(return_value=response)
        self.assertEqual(file_json(api,path,'a'*40,hashlib.sha256(raw).hexdigest()),{'review':'synthetic'})
        response['sha']='b'*40
        with self.assertRaises(Stop):file_json(api,path,'a'*40,hashlib.sha256(raw).hexdigest())
        response['sha']=blob_sha(raw)
        with self.assertRaises(Stop):file_json(api,path,'a'*40,'c'*64)

if __name__=='__main__':unittest.main()
