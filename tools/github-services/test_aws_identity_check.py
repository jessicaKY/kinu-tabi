import base64
import copy
import io
import json
import unittest
from contextlib import redirect_stdout, contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import test_identity_check as fixtures
import aws_identity_check as cd

def environment():
    return dict(fixtures.environment(),GITHUB_WORKFLOW=cd.WORKFLOW,GITHUB_WORKFLOW_REF=cd.WORKFLOW_REF,
                AWS_ENDPOINT_URL='https://wrong.invalid',HTTPS_PROXY='https://wrong.invalid',
                AWS_PROFILE='wrong',AWS_ACCESS_KEY_ID='ambient-secret')

def jwt(**change):
    claims={'iss':'https://token.actions.githubusercontent.com','aud':'sts.amazonaws.com',
            'sub':cd.SUBJECT,'repository_id':'1410039264','repository_owner_id':'55948621',
            'actor_id':'55948621','ref':'refs/heads/main','workflow':cd.WORKFLOW,
            'workflow_ref':cd.WORKFLOW_REF,'event_name':'workflow_dispatch','iat':990,'exp':1200}
    claims.update(change)
    return 'header.'+base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip('=')+'.signature'

class Memory(fixtures.Memory):
    def __init__(self):
        super().__init__()
        self.state['published']['sourceCommit']='a'*40
        self.state['serviceIdentities']['AWS-CD-01']={'candidateSha256':cd.PLAN,'configurationReadbackPassed':True}

class Tests(unittest.TestCase):
    def test_context_requires_aws_workflow_and_manual_actor(self):
        self.assertEqual(cd.context(environment(),1000)['id'],1234)
        for key in ('GITHUB_WORKFLOW','GITHUB_WORKFLOW_REF','GITHUB_EVENT_NAME','GITHUB_RUN_ATTEMPT','GITHUB_ACTOR_ID'):
            with self.subTest(key=key),self.assertRaises(ValueError):cd.context(dict(environment(),**{key:'wrong'}),1000)

    def test_claim_scope_and_expiry(self):
        cd.token_claims(jwt(),1000)
        for key,value in [('sub','wrong'),('aud','wrong'),('workflow_ref','wrong'),('actor_id','other'),
                          ('ref','refs/heads/other'),('exp',999),('iat',1001)]:
            with self.subTest(key=key),self.assertRaises(ValueError):cd.token_claims(jwt(**{key:value}),1000)

    def test_sts_and_document_only_no_credentials_on_command_line(self):
        calls=[];token=jwt();session='kinu-identity-1234'
        payloads=[]
        @contextmanager
        def handle(body):
            payloads.append(body)
            yield 42
        arn=f'arn:aws:sts::{cd.ACCOUNT}:assumed-role/{cd.ROLE}/{session}'
        base=Path(__file__).resolve().parent
        document_path=base/'aws-preparation/ssm-runtime-document.json'
        if not document_path.is_file():document_path=base.parent/'aws-preparation/ssm-runtime-document.json'
        document=json.loads(document_path.read_text())
        def run(cmd,**kwargs):
            calls.append((cmd,kwargs)); op=cmd[2]
            self.assertNotIn(token,' '.join(cmd));self.assertNotIn('ambient-secret',str(kwargs))
            self.assertNotIn('AWS_ENDPOINT_URL',kwargs['env']);self.assertNotIn('HTTPS_PROXY',kwargs['env'])
            self.assertEqual(kwargs['env']['AWS_MAX_ATTEMPTS'],'1')
            self.assertEqual(cmd[-1],'file:///proc/self/fd/42');self.assertEqual(kwargs['pass_fds'],(42,))
            if op=='assume-role-with-web-identity':
                self.assertEqual(payloads[-1]['WebIdentityToken'],token)
                self.assertNotIn('AWS_ACCESS_KEY_ID',kwargs['env'])
                value={'AssumedRoleUser':{'Arn':arn},'Credentials':{'AccessKeyId':'temporary-id','SecretAccessKey':'temporary-secret','SessionToken':'temporary-session'}}
            elif op=='get-caller-identity':value={'Account':cd.ACCOUNT,'Arn':arn}
            else:value={'Name':cd.DOCUMENT,'DocumentVersion':'2','DocumentType':'Command','Status':'Active','Content':json.dumps(document)}
            return SimpleNamespace(returncode=0,stdout=json.dumps(value),stderr='')
        reader=cd.AwsReader(environment(),lambda *a,**k:json.dumps({'value':token}).encode(),run,handle,clock=lambda:1000)
        result=reader.observe(cd.context(environment(),1000),1000)
        self.assertTrue(result['githubOidcExchangeTested']);self.assertFalse(result['sendCommandTested'])
        self.assertEqual([x[0][2] for x in calls],['assume-role-with-web-identity','get-caller-identity','get-document'])
        self.assertNotIn('temporary-secret',json.dumps(result))

    def test_token_minted_after_workflow_start_uses_current_clock(self):
        reader=cd.AwsReader(environment(),send=lambda *a,**k:json.dumps({'value':jwt(iat=1001)}).encode(),clock=lambda:1002)
        reader.cli=Mock(side_effect=RuntimeError('Reached STS'))
        with self.assertRaisesRegex(RuntimeError,'Reached STS'):reader.observe({'id':1234},1000)
        reader.cli.assert_called_once()
        self.assertEqual(reader.stage,'sts-exchange')

    def test_untrusted_token_url_and_write_operations_rejected(self):
        send=Mock();run=Mock()
        reader=cd.AwsReader(dict(environment(),ACTIONS_ID_TOKEN_REQUEST_URL='https://evil.invalid'),send,run)
        with self.assertRaises(ValueError):reader.observe({'id':1234},1000)
        send.assert_not_called()
        for service,op,body in [('ssm','send-command',{}),('iam','create-role',{}),('ssm','get-document',{'Name':'other'})]:
            with self.assertRaises(ValueError):reader.cli(service,op,body)
        run.assert_not_called()

    def test_cloud_failure_is_not_retried_or_printed(self):
        run=Mock(return_value=SimpleNamespace(returncode=1,stdout='secret',stderr='secret'))
        @contextmanager
        def handle(body):yield 42
        reader=cd.AwsReader(environment(),run=run,json_handle=handle)
        with self.assertRaises(ValueError) as raised:reader.cli('sts','get-caller-identity',{}, {'AccessKeyId':'id','SecretAccessKey':'key','SessionToken':'session'})
        self.assertEqual(run.call_count,1);self.assertNotIn('secret',str(raised.exception))

    def test_check_records_exact_proof_and_preserves_publication(self):
        s=Memory();before=copy.deepcopy(s.state['published']);r=Mock()
        r.observe.return_value={'githubOidcExchangeTested':True,'deployed':False}
        result=cd.check(s,r,cd.context(environment(),1000),1000)
        self.assertEqual(s.state['published'],before);self.assertIsNone(s.state['active'])
        self.assertEqual(s.state['serviceIdentityChecks'][-1],result)

    def test_failed_read_preserves_lock_and_no_retry(self):
        s=Memory();r=Mock();r.observe.side_effect=TimeoutError()
        with self.assertRaises(TimeoutError):cd.check(s,r,cd.context(environment(),1000),1000)
        self.assertEqual(r.observe.call_count,1);self.assertIsNotNone(s.state['active']);self.assertEqual(s.writes,1)

    def test_busy_unapproved_or_source_drift_stops_before_exchange(self):
        for kind in ('active','proof','source'):
            s=Memory();r=Mock()
            if kind=='active':s.state['active']={'owner':'other'}
            if kind=='proof':s.state['serviceIdentities']['AWS-CD-01']['candidateSha256']='wrong'
            if kind=='source':s.state['published']['sourceCommit']='b'*40
            with self.assertRaises(ValueError):cd.check(s,r,cd.context(environment(),1000),1000)
            r.observe.assert_not_called();self.assertEqual(s.writes,0)

    def test_replaced_lock_not_released(self):
        s=Memory();r=Mock()
        def replace(*args):s.state['active']={'owner':'other'};return {}
        r.observe.side_effect=replace
        with self.assertRaises(ValueError):cd.check(s,r,cd.context(environment(),1000),1000)
        self.assertEqual(s.state['active'],{'owner':'other'})

    def test_error_never_emits_raw_exception(self):
        out=io.StringIO()
        with redirect_stdout(out),patch.object(cd,'context',side_effect=RuntimeError('private-secret')):
            self.assertEqual(cd.main(),1)
        self.assertNotIn('private-secret',out.getvalue())

if __name__=='__main__':unittest.main()
