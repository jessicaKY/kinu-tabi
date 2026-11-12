import copy
import unittest
from unittest.mock import Mock
from common import Stop,digest
from aws_transport import AwsServiceIO,DOC_SHA
import ssm_contract


class AwsTransportTests(unittest.TestCase):
    def test_platform_hash_is_distinct_from_semantic_review_hash(self):
        import hashlib,json
        from pathlib import Path
        body=json.loads((Path(ssm_contract.__file__).parent/'ssm-runtime-document.json').read_text())
        submitted=json.dumps(body,sort_keys=True).encode()
        self.assertEqual(hashlib.sha256(submitted).hexdigest(),ssm_contract.RUNTIME_AWS_DOCUMENT_SHA)
        request=ssm_contract.runtime_request_preview('a'*64,DOC_SHA)
        self.assertEqual(request['DocumentHash'],'2143e4cdb8d24038545e48eef07aedb3a8e45308ff8d2dcd6e2b33a002969f76')
        self.assertNotEqual(request['DocumentHash'],DOC_SHA)

    def fixture(self):
        request=ssm_contract.runtime_request_preview('a'*64,DOC_SHA)
        op={'service':'hold-expiry'}
        plan={'operations':[op],'expiresAt':300}
        state={'authority':'github','enabled':True,'macPublisherEnabled':False,'published':{'version':1},
            'active':{'phase':'services-requested','ticket':digest(plan),'plan':plan,'index':0,
                'operation':op,'requestedAt':195,'publishedBefore':{'version':1},'requestSha256':digest(request)}}
        store=Mock();store.read.return_value=(state,'revision')
        io=AwsServiceIO(Mock(),store,clock=lambda:200)
        result={'Command':{'CommandId':'01234567-1234-1234-1234-123456789abc','InstanceIds':[ssm_contract.INSTANCE],
            'DocumentName':ssm_contract.DOCUMENT,'DocumentVersion':'2','Parameters':{'Ticket':['a'*64]}}}
        io.call=Mock(return_value=result)
        return io,state,request,result

    def test_exact_intent_sends_once(self):
        io,state,request,result=self.fixture()
        self.assertEqual(io.send_ssm(request),result)
        io.call.assert_called_once_with('send-command',request)

    def test_stale_lock_baseline_or_expired_plan_blocks(self):
        for mutation in ('sent','baseline','expired','old','hash'):
            io,state,request,_=self.fixture()
            if mutation=='sent':state['active']['phase']='services-sent'
            if mutation=='baseline':state['published']['version']=2
            if mutation=='expired':state['active']['plan']['expiresAt']=199
            if mutation=='old':state['active']['requestedAt']=100
            if mutation=='hash':state['active']['requestSha256']='b'*64
            with self.subTest(mutation=mutation),self.assertRaises(Stop):io.send_ssm(request)
            io.call.assert_not_called()

    def test_arbitrary_shell_instance_or_document_blocks(self):
        for key,value in [('DocumentName','AWS-RunShellScript'),('InstanceIds',['other']),
                          ('Parameters',{'commands':['id']}),('DocumentVersion','$LATEST'),('DocumentVersion','1')]:
            io,_,request,_=self.fixture();request[key]=value
            with self.subTest(key=key),self.assertRaises(Stop):io.send_ssm(request)
            io.call.assert_not_called()

    def test_timeout_never_retries(self):
        io,_,request,_=self.fixture();io.call.side_effect=TimeoutError()
        with self.assertRaises(TimeoutError):io.send_ssm(request)
        self.assertEqual(io.call.call_count,1)

    def test_mismatched_response_never_retries(self):
        io,_,request,result=self.fixture();result['Command']['InstanceIds']=['other']
        with self.assertRaises(Stop):io.send_ssm(request)
        self.assertEqual(io.call.call_count,1)

    def test_old_document_response_is_not_accepted(self):
        io,_,request,result=self.fixture();result['Command']['DocumentVersion']='1'
        with self.assertRaises(Stop):io.send_ssm(request)
        self.assertEqual(io.call.call_count,1)

    def test_readback_is_bound_to_instance_and_plugin(self):
        io,_,_,_=self.fixture();cid='01234567-1234-1234-1234-123456789abc'
        io.call.return_value={'CommandId':cid,'InstanceId':ssm_contract.INSTANCE,'PluginName':'publishApproved',
            'DocumentName':ssm_contract.DOCUMENT,'Status':'Success','ResponseCode':0}
        self.assertEqual(io.get_ssm(cid)['ResponseCode'],0)
        io.call.return_value['PluginName']='arbitrary'
        with self.assertRaises(Exception):io.get_ssm(cid)

    def test_not_yet_visible_invocation_is_pending_read_without_second_send(self):
        from contextlib import contextmanager
        @contextmanager
        def handle(body):yield 12
        credentials=lambda:{'AccessKeyId':'synthetic','SecretAccessKey':'synthetic',
            'SessionToken':'synthetic','Expiration':'synthetic'}
        run=Mock(return_value=Mock(returncode=255,stdout='',stderr=
            'An error occurred (InvocationDoesNotExist) when calling the GetCommandInvocation operation: missing'))
        io=AwsServiceIO(credentials,Mock(),run=run,json_handle=handle)
        result=io.get_ssm('01234567-1234-1234-1234-123456789abc')
        self.assertEqual(result['Status'],'Pending')
        self.assertTrue(result['invocationNotYetVisible'])
        self.assertEqual(run.call_count,1)
        self.assertIn('get-command-invocation',run.call_args.args[0])
        run.return_value.stderr='An error occurred (AccessDeniedException)'
        with self.assertRaises(Stop):io.get_ssm('01234567-1234-1234-1234-123456789abc')

    def test_real_document_arn_readback_preserves_success_and_failure(self):
        from release_plan import Stop as ContractStop
        io,_,_,_=self.fixture();cid='c7e27b91-d392-4c30-bffb-4b885ad70036'
        for status,code,expected in [('Success',0,'success'),('Failed',1,'failed')]:
            raw={'CommandId':cid,'InstanceId':ssm_contract.INSTANCE,'PluginName':'publishApproved',
                 'DocumentName':ssm_contract.DOCUMENT_ARN,'Status':status,'ResponseCode':code}
            io.call.return_value=raw
            observed=io.get_ssm(cid)
            self.assertEqual(ssm_contract.invocation_status(observed,cid)['status'],expected)
            self.assertEqual(raw['DocumentName'],ssm_contract.DOCUMENT_ARN)
        for document in (ssm_contract.DOCUMENT_ARN.replace('478815938270','000000000000'),
                         ssm_contract.DOCUMENT_ARN.replace('ap-east-2','ap-east-1'),
                         ssm_contract.DOCUMENT_ARN+'Other'):
            io.call.return_value=dict(raw,DocumentName=document)
            with self.assertRaises(ContractStop):io.get_ssm(cid)


if __name__=='__main__':unittest.main()
