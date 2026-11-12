import base64
import copy
import datetime
import hashlib
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
import test_identity_check as fixtures
import service_identity as cd


def environment():
    return dict(fixtures.environment(),GITHUB_WORKFLOW=cd.aws.WORKFLOW,INPUT_ACTION='執行已核准批次')


def state():
    p={'sourceCommit':'a'*40,'expiresAt':2000}
    s=fixtures.state();s['active']={'phase':'services-prepared','plan':p,
        'ticket':hashlib.sha256((json.dumps(p,sort_keys=True,separators=(',',':'))+'\n').encode()).hexdigest(),
        'publishedBefore':copy.deepcopy(s['published'])}
    return s


class Tests(unittest.TestCase):
    def test_old_aws_path_cannot_exchange_in_unified_runner(self):
        cd.context(environment(),1000)
        env=dict(environment(),GITHUB_WORKFLOW_REF=cd.google.REPO+'/.github/workflows/aws-services-cd.yml@refs/heads/main')
        with self.assertRaises(ValueError):cd.context(env,1000)

    def test_no_active_lock_means_no_token_request(self):
        store=Mock();store.read.return_value=(fixtures.state(),1);send=Mock()
        issuer=cd.Identities(environment(),store,clock=lambda:1000,send=send)
        for method in (issuer.aws,issuer.google):
            with self.assertRaises(ValueError):method()
        send.assert_not_called()

    def test_aws_verified_session_reused_only_while_current_lock_valid(self):
        store=Mock();store.read.return_value=(state(),1)
        creds={'AccessKeyId':'temporary-id','SecretAccessKey':'temporary-secret',
               'SessionToken':'temporary-token','Expiration':'1970-01-01T00:31:40Z'}
        reader=Mock(verified_credentials=creds)
        issuer=cd.Identities(environment(),store,clock=lambda:1000,aws_reader=reader)
        self.assertEqual(issuer.aws(),creds);self.assertEqual(issuer.aws(),creds)
        self.assertEqual(reader.observe.call_count,1)
        s=state();s['published']['sourceCommit']='c'*40;store.read.return_value=(s,2)
        with self.assertRaises(ValueError):issuer.aws()
        self.assertEqual(reader.observe.call_count,1)

    def test_google_exact_exchange_and_cache_no_credentials_returned_as_receipt(self):
        store=Mock();store.read.return_value=(state(),1)
        claims={'iss':'https://token.actions.githubusercontent.com','aud':cd.google.AUDIENCE,
            'repository_id':'1410039264','repository_owner_id':'55948621','actor_id':'55948621',
            'ref':'refs/heads/main','workflow_ref':cd.aws.WORKFLOW_REF,'workflow':cd.aws.WORKFLOW,
            'event_name':'workflow_dispatch','sub':cd.aws.SUBJECT,'iat':1000,'exp':1600}
        token='e30.'+base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip('=')+'.signature'
        calls=[]
        def send(url,headers,**kw):
            calls.append((url,headers,kw))
            if url==cd.google.STS_URL:return json.dumps({'access_token':'short-sts-token'}).encode()
            if url==cd.google.IAM_URL:
                return json.dumps({'accessToken':'short-service-token','expireTime':'1970-01-01T00:26:40Z'}).encode()
            return json.dumps({'value':token}).encode()
        issuer=cd.Identities(environment(),store,clock=lambda:1000,send=send)
        self.assertEqual(issuer.google(),'short-service-token')
        self.assertEqual(issuer.google(),'short-service-token');self.assertEqual(len(calls),3)
        self.assertEqual(json.loads(calls[-1][2]['data'])['lifetime'],'600s')
        self.assertNotIn(token,calls[1][0]);self.assertNotIn(token,calls[2][0])

    def test_expired_failed_batch_allows_only_readonly_identity(self):
        value=state();value['active']['phase']='services-recovery-required'
        value['active']['plan']['expiresAt']=900
        value['active']['ticket']=hashlib.sha256((json.dumps(value['active']['plan'],sort_keys=True,separators=(',',':'))+'\n').encode()).hexdigest()
        value['published']['recoveryRequired']=True
        store=Mock();store.read.return_value=(value,1)
        cd.Identities(dict(environment(),INPUT_ACTION='查核既有批次'),store,clock=lambda:1000).gate()
        with self.assertRaises(ValueError):cd.Identities(environment(),store,clock=lambda:1000).gate()
        value['published']['sourceCommit']='f'*40
        with self.assertRaises(ValueError):
            cd.Identities(dict(environment(),INPUT_ACTION='查核既有批次'),store,clock=lambda:1000).gate()

    def test_wrong_actor_token_rejected_before_sts(self):
        store=Mock();store.read.return_value=(state(),1)
        token='e30.'+base64.urlsafe_b64encode(b'{"actor_id":"other"}').decode().rstrip('=')+'.sig'
        send=Mock(return_value=json.dumps({'value':token}).encode())
        issuer=cd.Identities(environment(),store,clock=lambda:1000,send=send)
        with self.assertRaises(ValueError):issuer.google()
        self.assertEqual(send.call_count,1)

if __name__=='__main__':unittest.main()
