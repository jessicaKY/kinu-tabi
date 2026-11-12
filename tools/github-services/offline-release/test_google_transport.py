import copy
import json
import unittest
from unittest.mock import Mock
from common import Stop,digest
from google_transport import GoogleServiceIO,SERVICE_URL,OPERATIONS,REGISTRY_URL
from test_offline_release import mcp_fixture
import mcp_plan


class GoogleTransportTests(unittest.TestCase):
    def fixture(self):
        _,_,compiled,staged,_=mcp_fixture()
        request=compiled['stageRequest']
        op={'service':'mcp','kind':'stage','candidate':{'revision':compiled['candidateRevision'],'image':compiled['candidateImage']}}
        plan={'operations':[op],'expiresAt':300}
        state={'authority':'github','enabled':True,'macPublisherEnabled':False,'published':{},
               'active':{'phase':'services-requested','ticket':digest(plan),'plan':plan,'index':0,
                         'operation':op,'requestSha256':digest(request),'publishedBefore':{},'requestedAt':195}}
        store=Mock();store.read.return_value=(state,'revision')
        send=Mock(return_value=json.dumps({'name':OPERATIONS+'operation-1'}).encode())
        io=GoogleServiceIO(lambda:'in-memory-short-token',store,send=send,clock=lambda:200)
        return io,state,request,compiled,staged,send

    def test_no_cloud_write_without_exact_persisted_intent(self):
        for tamper in ('phase','request','ticket','operation','expired','baseline','stale'):
            io,state,request,_,_,send=self.fixture()
            if tamper=='phase':state['active']['phase']='services-sent'
            if tamper=='request':request['body']['template']['timeout']='900s'
            if tamper=='ticket':state['active']['ticket']='f'*64
            if tamper=='operation':state['active']['operation']=dict(state['active']['operation'],kind='promote')
            if tamper=='expired':state['active']['plan']['expiresAt']=199
            if tamper=='baseline':state['published']['sourceCommit']='f'*40
            if tamper=='stale':state['active']['requestedAt']=100
            with self.assertRaises(Stop):io.patch_mcp(request)
            send.assert_not_called()

    def test_write_is_once_and_ambiguous_response_never_retried(self):
        io,_,request,_,_,send=self.fixture()
        send.side_effect=TimeoutError('synthetic transport timeout')
        with self.assertRaises(TimeoutError):io.patch_mcp(request)
        self.assertEqual(send.call_count,1)
        self.assertTrue(send.call_args.args[0].startswith(SERVICE_URL+'?'))

    def test_wrong_operation_result_does_not_trigger_second_write(self):
        io,_,request,_,_,send=self.fixture()
        send.return_value=b'{"name":"projects/other/locations/asia-east1/operations/wrong"}'
        with self.assertRaises(Stop):io.patch_mcp(request)
        self.assertEqual(send.call_count,1)

    def test_probe_is_readonly_and_does_not_forward_cloud_token(self):
        io,_,_,compiled,staged,send=self.fixture()
        staged['uri']='https://kinu-tabi-mcp-test-example.a.run.app'
        compiled['protectedSha256']=digest(mcp_plan.protected(staged))
        for row in staged['trafficStatuses']:
            if row.get('tag'):row['uri']='https://'+compiled['tag']+'---kinu-tabi-mcp-test-example.a.run.app'
        send.side_effect=[json.dumps(staged).encode(),b'{"status":"ok","productionVersion":"2.0.0","mcpEndpoint":"/catalog/mcp"}']
        proof=io.probe_mcp(compiled,210)
        self.assertTrue(proof['passed'])
        self.assertEqual(send.call_args_list[1].args[1],{})
        self.assertEqual(send.call_args_list[1].args[0],staged['trafficStatuses'][1]['uri']+'/health')

    def test_candidate_url_cannot_redirect_probe_to_another_host(self):
        io,_,_,compiled,staged,send=self.fixture()
        staged['uri']='https://kinu-tabi-mcp-test-example.a.run.app'
        compiled['protectedSha256']=digest(mcp_plan.protected(staged))
        staged['trafficStatuses'][1]['uri']='https://attacker.invalid'
        send.return_value=json.dumps(staged).encode()
        with self.assertRaises(Stop):io.probe_mcp(compiled,210)
        self.assertEqual(send.call_count,1)

    def test_operations_outside_region_rejected_before_token(self):
        io,_,_,_,_,send=self.fixture()
        with self.assertRaises(Stop):io.get_mcp_operation('projects/other/locations/asia-east1/operations/x')
        send.assert_not_called()

    def test_registry_candidate_requires_exact_digest_in_fixed_repository(self):
        io,_,_,compiled,_,send=self.fixture()
        image=compiled['candidateImage'];send.return_value=json.dumps({'uri':image}).encode()
        self.assertEqual(io.verify_registry_image(image),{'image':image,'present':True})
        self.assertEqual(send.call_args.args[0],REGISTRY_URL+image.split('@sha256:')[1])
        self.assertEqual(send.call_args.kwargs['method'],'GET')
        send.return_value=json.dumps({'uri':image[:-1]+'0'}).encode()
        with self.assertRaises(Stop):io.verify_registry_image(image)
        send.reset_mock()
        for invalid in (image.replace('kinu-mcp-test','other'),image.split('@')[0]+':latest'):
            with self.assertRaises(Stop):io.verify_registry_image(invalid)
        send.assert_not_called()

    def test_registry_writes_are_not_allowed(self):
        io,_,_,_,_,send=self.fixture()
        with self.assertRaises(Stop):io.call(REGISTRY_URL+'a'*64,'PATCH',{})
        send.assert_not_called()


if __name__=='__main__':unittest.main()
