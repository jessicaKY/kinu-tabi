import copy
import io
import json
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout
import identity_check as cd

def environment():
    return {'GITHUB_ACTIONS':'true','GITHUB_EVENT_NAME':'workflow_dispatch',
        'GITHUB_REPOSITORY':cd.REPO,'GITHUB_REPOSITORY_ID':'1410039264',
        'GITHUB_REPOSITORY_OWNER_ID':'55948621','GITHUB_REF':'refs/heads/main',
        'GITHUB_ACTOR_ID':'55948621','GITHUB_ACTOR':'jessicaKY','GITHUB_TRIGGERING_ACTOR':'jessicaKY',
        'GITHUB_RUN_ATTEMPT':'1','GITHUB_RUN_ID':'1234','GITHUB_SHA':'a'*40,
        'GITHUB_WORKFLOW_REF':cd.REPO+'/.github/workflows/services-cd.yml@refs/heads/main',
        'INPUT_CONFIRM':'true','INPUT_ACTION':'只查身分，不部署',
        'INPUT_QUOTA':json.dumps({'checkedAt':1000,'computeUsedUSD':1,'computeLimitUSD':12,'noPaidOverage':True}),
        'ACTIONS_ID_TOKEN_REQUEST_URL':'https://test.actions.githubusercontent.com/token?api-version=2',
        'ACTIONS_ID_TOKEN_REQUEST_TOKEN':'private-request-token'}

def state():
    return {'version':1,'enabled':True,'authority':'github','macPublisherEnabled':False,'active':None,
        'published':{'sourceCommit':'b'*40,'recoveryRequired':False,'mcpDeployment':{
            'revision':'kinu-tabi-mcp-test-r1','image':'registry/image@sha256:'+'c'*64}},
        'serviceIdentities':{'GCP-CD-01':{'passed':True,'planSha256':cd.PLAN,
            'publisher':cd.PUBLISHER,'userManagedKeys':0}}}

def observed():
    rev=cd.SERVICE+'/revisions/kinu-tabi-mcp-test-r1'
    return {'name':cd.SERVICE,'latestReadyRevision':rev,'latestCreatedRevision':rev,
        'template':{'serviceAccount':cd.RUNTIME,'containers':[{'image':state()['published']['mcpDeployment']['image']}]},
        # Actual v2 service GET: latest*Revision are full paths; traffic revision is short.
        'trafficStatuses':[{'revision':'kinu-tabi-mcp-test-r1','percent':100}]}, {'name':cd.REGISTRY,'format':'DOCKER'}

class Memory:
    def __init__(self): self.state=state(); self.rev=1; self.writes=0
    def read(self): return copy.deepcopy(self.state),self.rev
    def write(self,rev,value,message):
        if rev!=self.rev: raise cd.Stop('CAS conflict')
        self.state=copy.deepcopy(value); self.rev+=1; self.writes+=1; return self.rev

class Reader:
    def observe(self): return observed()

class Tests(unittest.TestCase):
    def test_context_rejects_wrong_identity_source_replay_and_action(self):
        env=environment(); self.assertEqual(cd.context(env,1000)['id'],1234)
        for field in ['GITHUB_EVENT_NAME','GITHUB_REPOSITORY_ID','GITHUB_REPOSITORY_OWNER_ID',
                      'GITHUB_ACTOR_ID','GITHUB_REF','GITHUB_TRIGGERING_ACTOR','GITHUB_WORKFLOW_REF',
                      'GITHUB_RUN_ATTEMPT','INPUT_ACTION','INPUT_CONFIRM']:
            with self.subTest(field=field), self.assertRaises(cd.Stop):
                cd.context(dict(env,**{field:'wrong'}),1000)

    def test_unknown_stale_future_or_excess_quota_stops(self):
        for change in [{'checkedAt':0},{'checkedAt':10000},{'computeUsedUSD':9.6},
                       {'computeLimitUSD':100},{'noPaidOverage':False}]:
            env=environment(); q=json.loads(env['INPUT_QUOTA']); q.update(change);env['INPUT_QUOTA']=json.dumps(q)
            with self.subTest(change=change),self.assertRaises(cd.Stop):cd.context(env,4000)

    def test_success_preserves_publication_and_releases_own_lock(self):
        s=Memory(); before=copy.deepcopy(s.state['published'])
        result=cd.check(s,Reader(),cd.context(environment(),1000),1000)
        self.assertTrue(result['githubOidcExchangeTested']);self.assertFalse(result['deployed'])
        self.assertFalse(result['authorizationMutationTested'])
        self.assertEqual(s.state['published'],before);self.assertIsNone(s.state['active']);self.assertEqual(s.writes,2)

    def test_occupied_or_unverified_state_never_contacts_google(self):
        for kind in ['active','recovery','proof','authority']:
            s=Memory()
            if kind=='active':s.state['active']={'owner':'other'}
            if kind=='recovery':s.state['published']['recoveryRequired']=True
            if kind=='proof':s.state['serviceIdentities']['GCP-CD-01']['planSha256']='wrong'
            if kind=='authority':s.state['authority']='local'
            with patch.object(Reader,'observe') as read,self.assertRaises(cd.Stop):
                cd.check(s,Reader(),{},1000)
            read.assert_not_called();self.assertEqual(s.writes,0)

    def test_network_failure_keeps_lock_without_retry(self):
        s=Memory()
        with patch.object(Reader,'observe',side_effect=cd.Stop('failure')) as read,self.assertRaises(cd.Stop):
            cd.check(s,Reader(),{},1000)
        self.assertEqual(read.call_count,1);self.assertEqual(s.writes,1);self.assertIsNotNone(s.state['active'])

    def test_changed_lock_is_never_released(self):
        s=Memory()
        def replace(): s.state['active']={'owner':'other'};return observed()
        with patch.object(Reader,'observe',side_effect=replace),self.assertRaises(cd.Stop):cd.check(s,Reader(),{},1000)
        self.assertEqual(s.state['active'],{'owner':'other'});self.assertEqual(s.writes,1)

    def test_revision_image_runtime_traffic_and_registry_drift(self):
        for kind in ['revision','image','runtime','traffic','registry','reconciling']:
            service,registry=observed()
            if kind=='revision':service['latestCreatedRevision']='changed'
            if kind=='image':service['template']['containers'][0]['image']='changed'
            if kind=='runtime':service['template']['serviceAccount']='changed'
            if kind=='traffic':service['trafficStatuses'][0]['percent']=99
            if kind=='registry':registry['name']='changed'
            if kind=='reconciling':service['reconciling']=True
            with self.subTest(kind=kind),self.assertRaises(cd.Stop):cd.verify_service(service,registry,state()['published'])

    def test_exchange_only_calls_token_endpoints_and_fixed_gets(self):
        calls=[]
        def send(url,headers=None,**kwargs):
            calls.append((url,headers,kwargs))
            if url.startswith('https://test.actions.githubusercontent.com/'):
                return b'{"value":"private-oidc"}'
            if url==cd.STS_URL:
                self.assertNotIn('Authorization',headers)
                self.assertEqual(json.loads(kwargs['data'])['audience'],cd.AUDIENCE)
                return b'{"access_token":"private-federated"}'
            if url==cd.IAM_URL:
                self.assertEqual(json.loads(kwargs['data'])['lifetime'],'600s')
                return b'{"accessToken":"private-google"}'
            return json.dumps(observed()[0 if url==cd.SERVICE_URL else 1]).encode()
        reader=cd.GoogleReader(environment(),send)
        self.assertEqual(reader.observe(),observed());self.assertEqual(len(calls),5)
        self.assertEqual([c[0] for c in calls if c[2].get('method')=='POST'],[cd.STS_URL,cd.IAM_URL])
        for url,body in [(cd.SERVICE_URL,{}),(cd.REGISTRY_URL,{}),('https://evil.invalid',None)]:
            with self.assertRaises(cd.Stop):reader.call(url,'secret',body)

    def test_untrusted_oidc_url_cannot_receive_credential(self):
        for url in ['http://test.actions.githubusercontent.com/token','https://evil.invalid/token',
                    'https://test.actions.githubusercontent.com.evil.invalid/',
                    'https://user@test.actions.githubusercontent.com/token']:
            env=environment();env['ACTIONS_ID_TOKEN_REQUEST_URL']=url
            with patch.object(cd,'request') as req,self.assertRaises(cd.Stop):cd.GoogleReader(env,req).observe()
            req.assert_not_called()

    def test_error_output_never_contains_raw_exception_or_token(self):
        out=io.StringIO()
        with patch.object(cd,'context',side_effect=RuntimeError('private-secret')),redirect_stdout(out):
            self.assertEqual(cd.main(),1)
        self.assertNotIn('private-secret',out.getvalue())

if __name__=='__main__':unittest.main()
