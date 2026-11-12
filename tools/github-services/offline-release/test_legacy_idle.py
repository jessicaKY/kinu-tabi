import copy
import hashlib
import unittest
from common import Stop
from legacy_idle import source_boundary,verify_frozen


class LegacyIdleTests(unittest.TestCase):
    def setUp(self):
        self.source=b'import time\ndef main():\n    while True:\n        work()\n        time.sleep(30)\nmain()\n'
        self.hash=hashlib.sha256(self.source).hexdigest()
        self.boundary=source_boundary('hold-expiry',self.source,self.hash)
        self.observation={'containerId':'a'*64,'imageId':'sha256:'+'b'*64,'running':True,'paused':True,
            'pid':1000,'startedAt':'fixed','restarts':0,'taskCount':1,'childCount':0,'sourceSha256':self.hash}
        self.stack=[{'pid':1000,'owns_gil':False,'process_info':None,'frames':[
            {'name':'main','filename':'/app/app/expire_holds.py','line':5,'locals':None},
            {'name':'<module>','filename':'/app/app/expire_holds.py','line':6,'locals':None}]}]

    def check(self,before=None,after=None,stack=None):
        return verify_frozen(self.boundary,before or self.observation,after or self.observation,
                             stack or self.stack,self.observation['imageId'])

    def test_exact_frozen_boundary_is_evidence_not_authorization(self):
        proof=self.check();self.assertTrue(proof['frozenAtVerifiedIdleBoundary'])
        self.assertFalse(proof['replacementAuthorized']);self.assertFalse(proof['databaseUncertaintyChecked'])

    def test_business_sleep_rejected(self):
        for field,value in [('name','work'),('line',4),('filename','/app/app/other.py')]:
            stack=copy.deepcopy(self.stack);stack[0]['frames'][0][field]=value
            with self.subTest(field=field),self.assertRaises(Stop):self.check(stack=stack)

    def test_not_frozen_or_changed_process_rejected(self):
        for field,value in [('paused',False),('pid',1001),('restarts',1),('taskCount',2),('childCount',1)]:
            changed=dict(self.observation,**{field:value})
            with self.subTest(field=field),self.assertRaises(Stop):self.check(after=changed)

    def test_matching_extra_thread_still_rejected(self):
        changed=dict(self.observation,taskCount=2)
        with self.assertRaises(Stop):self.check(before=changed,after=changed)

    def test_gil_and_locals_are_not_accepted(self):
        stack=copy.deepcopy(self.stack);stack[0]['owns_gil']=True
        with self.assertRaises(Stop):self.check(stack=stack)
        stack=copy.deepcopy(self.stack);stack[0]['frames'][0]['locals']={}
        with self.assertRaises(Stop):self.check(stack=stack)

    def test_wrong_source_or_nonfinal_sleep_rejected(self):
        with self.assertRaises(Stop):source_boundary('hold-expiry',self.source,'f'*64)
        raw=self.source.replace(b'        time.sleep(30)',b'        if ready:\n            time.sleep(30)')
        with self.assertRaises(Stop):source_boundary('hold-expiry',raw,hashlib.sha256(raw).hexdigest())


if __name__=='__main__':unittest.main()
