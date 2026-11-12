import copy
import json
from pathlib import Path
from urllib.parse import quote
import unittest
from unittest.mock import Mock
import review_identity as r

class ApiError(Exception):
    def __init__(self,code):self.response={'Error':{'Code':code}}

class ReviewTests(unittest.TestCase):
    def setUp(self):
        path=Path(__file__).resolve().parent.parent/'aws-preparation'
        self.c=json.loads((path/'AWS-CD-01.json').read_text());self.d=json.loads((path/'ssm-document.json').read_text())
        self.empty={'account':r.ACCOUNT,'region':r.REGION,'provider':None,'role':None,'document':None,
            'instances':[{'instanceId':r.INSTANCE,'pingStatus':'Online','platformType':'Linux','agentVersion':'3.3.5390.0'}]}
    def complete(self):
        x=copy.deepcopy(self.empty)
        x['provider']={'url':'token.actions.githubusercontent.com','clientIDs':['sts.amazonaws.com']}
        x['role']={'arn':f'arn:aws:iam::{r.ACCOUNT}:role/{r.ROLE}','trustPolicy':self.c['trustPolicy'],
            'maxSessionDuration':3600,'attachedPolicies':[],'inlineNames':[r.POLICY],
            'permissionsBoundary':None,'inlinePolicy':self.c['permissions']}
        x['document']={'name':r.DOCUMENT,'version':'1','type':'Command','status':'Active',
            'content':self.d,'attachments':[],'requires':[]}
        return x
    def test_preflight_only_previews_four_fixed_actions(self):
        x=r.preflight(self.empty,self.c,self.d)
        self.assertEqual(len(x['actionsPreview']),4);self.assertEqual(x['writes'],0)
        self.assertFalse(x['authorized']);self.assertFalse(x['sharedLockAcquired'])
    def test_existing_partial_resource_stops(self):
        for key in ('provider','role','document'):
            x=copy.deepcopy(self.empty);x[key]={}
            with self.assertRaises(r.Stop):r.preflight(x,self.c,self.d)
    def test_error_is_not_absence(self):
        for code in ('AccessDenied','Throttling','ServiceFailure'):
            with self.assertRaises(ApiError):r.absent_only(Mock(side_effect=ApiError(code)),'NoSuchEntity')
        self.assertIsNone(r.absent_only(Mock(side_effect=ApiError('NoSuchEntity')),'NoSuchEntity'))
    def test_wrong_account_or_document_stops(self):
        x=copy.deepcopy(self.empty);x['account']='wrong'
        with self.assertRaises(r.Stop):r.preflight(x,self.c,self.d)
        d=copy.deepcopy(self.d);d['description']='changed'
        with self.assertRaises(r.Stop):r.preflight(self.empty,self.c,d)
    def test_old_agent_or_offline_stops(self):
        for key,value in [('agentVersion','3.3.1000.0'),('pingStatus','ConnectionLost')]:
            x=copy.deepcopy(self.empty);x['instances'][0][key]=value
            with self.assertRaises(r.Stop):r.preflight(x,self.c,self.d)
    def test_readback_matches_but_does_not_claim_live_exchange(self):
        result=r.readback(self.complete(),self.c,self.d)
        self.assertTrue(result['configurationReadbackPassed']);self.assertFalse(result['stsExchangeTested'])
        self.assertFalse(result['deployment'])
    def test_extra_permissions_or_changed_trust_stops(self):
        for key,value in [('attachedPolicies',[{'PolicyArn':'admin'}]),('inlineNames',[r.POLICY,'extra']),
                          ('trustPolicy',{}),('inlinePolicy',{})]:
            x=self.complete();x['role'][key]=value
            with self.assertRaises(r.Stop):r.readback(x,self.c,self.d)
    def test_extra_audience_or_document_version_stops(self):
        x=self.complete();x['provider']['clientIDs'].append('other')
        with self.assertRaises(r.Stop):r.readback(x,self.c,self.d)
        x=self.complete();x['document']['version']='2'
        with self.assertRaises(r.Stop):r.readback(x,self.c,self.d)
    def test_encoded_policy(self):
        self.assertEqual(r.decode_policy(quote(json.dumps(self.c['trustPolicy']))),self.c['trustPolicy'])

if __name__=='__main__':unittest.main()
