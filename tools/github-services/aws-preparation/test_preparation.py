import copy
import hashlib
import io
import json
from pathlib import Path
import tempfile
import tarfile
import unittest
from unittest.mock import patch
import release_plan as p
import host_executor as host
import archive_check as archive
import ssm_contract as ssm
import prepare_package as package

def fixture():
    base={'services':{'api':{'imageId':'sha256:'+'a'*64,'composeFiles':['/opt/kinu/compose.yaml']}},
          'configFiles':{'/opt/kinu/compose.yaml':'c'*64}}
    item={'imageId':'sha256:'+'b'*64,'archiveSha256':'d'*64,'sourceCommit':'e'*40,
          'sourceMapSha256':'f'*64,'architecture':'arm64','offHostVerified':True,
          'sensitiveLayerReviewPassed':True,'restoreLoadVerified':True}
    plan={'version':1,'service':'api','instance':p.INSTANCE,'region':p.REGION,'createdAt':100,
          'expiresAt':1000,'baselineSha256':p.digest(base),'candidate':item,
          'previous':dict(item,imageId='sha256:'+'a'*64),'schema':p.SCHEMA,
          'changesDatabase':False,'changesConfig':False,
          'ci':{'sourceCommit':'e'*40,'runId':1,'attempt':1,'conclusion':'success','evidenceSha256':'1'*64},
          'approval':{'actor':'jessicaKY','deploymentAllowed':True,'rollbackAllowed':False},
          'coordination':'jessicaKY/kinu-tabi:cd/state:release-state/frontend.json'}
    return plan,base

class Store:
    def __init__(self):
        self.rev=0;self.state={'authority':'github','enabled':True,'macPublisherEnabled':False,
            'active':None,'published':{'sourceCommit':'2'*40,'recoveryRequired':False}};self.records=[]
    def read(self):return copy.deepcopy(self.state),self.rev
    def write(self,rev,state,message):
        p.need(rev==self.rev,'CAS conflict');self.state=copy.deepcopy(state);self.rev+=1
    def write_with_evidence(self,rev,state,record,message):
        self.write(rev,state,message);self.records.append(copy.deepcopy(record))

class Adapter:
    def __init__(self):self.sends=0
    def preflight(self,active):pass
    def send(self,ticket):self.sends+=1;return '00000000-0000-0000-0000-000000000001'
    def inspect(self,command):return {'status':'success'}
    def verify_evidence(self,active,evidence):pass

class PlanTests(unittest.TestCase):
    def setUp(self):self.plan,self.base=fixture()
    def test_fixed_single_service_no_pull(self):
        c=p.compile_plan(self.plan,self.base,200)
        self.assertEqual(c['releaseCommand'][-1],'api');self.assertIn('--no-deps',c['releaseCommand'])
        self.assertEqual(c['releaseOverride'],{'services':{'api':{'image':'sha256:'+'b'*64}}})
        self.assertFalse(c['automaticRollback'])
    def test_wrong_scope(self):
        for key,value in [('service','db'),('instance','another'),('schema','0020'),('changesDatabase',True),
                          ('changesConfig',True),('coordination','local')]:
            with self.subTest(key=key):
                x=copy.deepcopy(self.plan);x[key]=value
                with self.assertRaises(p.Stop):p.compile_plan(x,self.base,200)
    def test_missing_archives_block(self):
        for field in ('offHostVerified','sensitiveLayerReviewPassed','restoreLoadVerified'):
            for side in ('candidate','previous'):
                x=copy.deepcopy(self.plan);x[side][field]=False
                with self.assertRaises(p.Stop):p.validate(x,self.base,200)
    def test_expiry(self):
        for now in (99,1000,1001):
            with self.assertRaises(p.Stop):p.validate(self.plan,self.base,now)
    def test_wrong_ci_or_approval(self):
        self.plan['ci']['sourceCommit']='a'*40
        with self.assertRaises(p.Stop):p.validate(self.plan,self.base,200)
        self.plan,self.base=fixture();self.plan['approval']['deploymentAllowed']=False
        with self.assertRaises(p.Stop):p.validate(self.plan,self.base,200)
    def test_config_traversal(self):
        self.base['services']['api']['composeFiles']=['/opt/kinu/../evil']
        self.plan['baselineSha256']=p.digest(self.base)
        with self.assertRaises(p.Stop):p.compile_plan(self.plan,self.base,200)

class TransactionTests(unittest.TestCase):
    def setUp(self):
        self.plan,self.base=fixture();self.s=Store();self.a=Adapter();self.tx=p.Transaction(self.s,self.a)
    def prepare(self):return self.tx.prepare(self.plan,self.base,200)
    def evidence(self,ticket):
        return {'ticket':ticket,'commandId':self.s.state['active']['commandId'],'service':'api',
            'imageId':self.plan['candidate']['imageId'],'sourceCommit':'e'*40,'checkedAt':220,
            'host':{'passed':True,'otherServicesUnchanged':True,'configUnchanged':True,'schema':p.SCHEMA},
            'entries':{u:{'passed':True,'reportSha256':'4'*64,'testedThisRun':not u.startswith('http:')}
                for u in ('https://www.jessicakylin.com','https://kinu-tabi.vercel.app',
                          'https://43.213.13.28','http://127.0.0.1:5173')},
            'sourceArchive':'5'*64,'artifactArchive':'6'*64,'unchangedBusinessEvidence':'7'*64}
    def test_lock_blocks_other_preparation(self):
        self.prepare()
        with self.assertRaises(p.Stop):self.prepare()
    def test_plan_copied_and_mutation_detected(self):
        t=self.prepare();self.plan['service']='db'
        self.assertEqual(self.s.state['active']['plan']['service'],'api')
        self.s.state['active']['compiled']['candidateImage']='evil'
        with self.assertRaises(p.Stop):self.tx.dispatch(t,210)
        self.assertEqual(self.a.sends,0)
    def test_cas_conflict_prevents_send(self):
        t=self.prepare()
        with patch.object(self.s,'write',side_effect=p.Stop('conflict')):
            with self.assertRaises(p.Stop):self.tx.dispatch(t,210)
        self.assertEqual(self.a.sends,0)
    def test_ambiguous_send_never_retries(self):
        t=self.prepare()
        with patch.object(self.a,'send',side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):self.tx.dispatch(t,210)
        self.assertEqual(self.s.state['active']['phase'],'service-dispatch-requested')
        with self.assertRaises(p.Stop):self.tx.dispatch(t,211)
    def test_failure_holds_lock(self):
        t=self.prepare();self.tx.dispatch(t,210)
        with patch.object(self.a,'inspect',return_value={'status':'failed'}):self.tx.inspect(t)
        self.assertTrue(self.s.state['published']['recoveryRequired']);self.assertIsNotNone(self.s.state['active'])
    def test_pending_does_not_complete(self):
        t=self.prepare();self.tx.dispatch(t,210)
        with patch.object(self.a,'inspect',return_value={'status':'pending'}):self.tx.inspect(t)
        with self.assertRaises(p.Stop):self.tx.complete(t,self.evidence(t),230)
    def test_success_waits_evidence_then_atomic_complete(self):
        original=copy.deepcopy(self.s.state['published']);t=self.prepare();self.tx.dispatch(t,210);self.tx.inspect(t)
        self.assertIsNotNone(self.s.state['active']);self.tx.complete(t,self.evidence(t),230)
        self.assertIsNone(self.s.state['active']);self.assertEqual(self.s.state['published'],original)
        self.assertEqual(len(self.s.records),1)
    def test_wrong_evidence_and_archive_failure_hold_lock(self):
        t=self.prepare();self.tx.dispatch(t,210);self.tx.inspect(t);e=self.evidence(t);e['imageId']='wrong'
        with self.assertRaises(p.Stop):self.tx.complete(t,e,230)
        with patch.object(self.s,'write_with_evidence',side_effect=OSError):
            with self.assertRaises(OSError):self.tx.complete(t,self.evidence(t),230)
        self.assertIsNotNone(self.s.state['active'])

class HostTests(unittest.TestCase):
    def setUp(self):
        plan,base=fixture();self.c=p.compile_plan(plan,base,200)
        self.before={'selected':{'imageId':self.c['expectedImage'],'running':True,'configFiles':self.c['configFiles'],
            'candidateImageId':self.c['candidateImage'],'candidateArchitecture':'arm64'},
            'others':{'worker':{'id':'unchanged','running':True}},'health':'healthy'}
        self.after=copy.deepcopy(self.before);self.after['selected'].update(imageId=self.c['candidateImage'],
            composeFiles=list(self.c['configFiles'])+[self.c['directory']+'/release.json'])
    def test_host_success_one_command(self):
        states=iter([self.before,self.after]);commands=[];journal=[]
        result=host.activate(self.c,commands.append,lambda:next(states),journal.append)
        self.assertEqual(len(commands),1);self.assertFalse(result['cloudAcceptanceComplete'])
        self.assertEqual(journal[0],'activation-requested')
    def test_host_post_changes_rejected(self):
        for change in ('config','chain','other','health'):
            after=copy.deepcopy(self.after)
            if change=='config':after['selected']['configFiles']={}
            if change=='chain':after['selected']['composeFiles']=[]
            if change=='other':after['others']={}
            if change=='health':after['health']='unhealthy'
            states=iter([self.before,after]);journal=[]
            with self.assertRaises(p.Stop):host.activate(self.c,lambda _:None,lambda:next(states),journal.append)
            self.assertEqual(journal[-1],'recovery-required')
    def test_timeout_does_not_rollback(self):
        commands=[];journal=[]
        def run(c):commands.append(c);raise TimeoutError()
        with self.assertRaises(TimeoutError):host.activate(self.c,run,lambda:self.before,journal.append)
        self.assertEqual(len(commands),1);self.assertEqual(journal[-1],'recovery-required')
    def test_real_execution_always_disabled(self):
        with patch.object(host.os,'geteuid',return_value=0),patch.object(host,'command') as cmd:
            with self.assertRaises(p.Stop):host.execute('a'*64)
            cmd.assert_not_called()
    def test_durable_file_replay_and_symlink_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/'record';host.durable_new(f,b'one')
            with self.assertRaises(FileExistsError):host.durable_new(f,b'two')
            link=Path(d)/'link';link.symlink_to(f)
            with self.assertRaises(OSError):host.durable_new(link,b'two')
            self.assertEqual(f.read_bytes(),b'one')

def tar_bytes(entries):
    out=io.BytesIO()
    with tarfile.open(fileobj=out,mode='w') as t:
        for name,data in entries:
            m=tarfile.TarInfo(name);m.size=len(data);t.addfile(m,io.BytesIO(data))
    return out.getvalue()

class ArchiveTests(unittest.TestCase):
    def bundle(self,entries):
        layer=tar_bytes(entries);diff='sha256:'+hashlib.sha256(layer).hexdigest()
        raw=json.dumps({'architecture':'arm64','os':'linux','rootfs':{'diff_ids':[diff]},'config':{'Env':[]}}).encode()
        expected={'imageId':'sha256:'+hashlib.sha256(raw).hexdigest(),'layers':[diff]}
        tar=tar_bytes([('manifest.json',json.dumps([{'Config':'config.json','Layers':['layer.tar']}]).encode()),
                       ('config.json',raw),('layer.tar',layer)])
        return tar,expected
    def inspect(self,raw,expected):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/'image.tar';f.write_bytes(raw);return archive.inspect_archive(f,expected)
    def test_integrity_is_not_clearance_or_restore(self):
        result=self.inspect(*self.bundle([('app/main.py',b'print(1)')]))
        self.assertTrue(result['integrityVerified']);self.assertFalse(result['sensitiveLayerReviewPassed'])
        self.assertFalse(result['restoreLoadVerified'])
    def test_deleted_secret_layer_still_flagged_without_value(self):
        result=self.inspect(*self.bundle([('app/.env',b'password=example-secret-value'),('app/.wh..env',b'')]))
        self.assertTrue(result['findings']);self.assertNotIn('example-secret-value',json.dumps(result))
        self.assertNotIn('app/.env',json.dumps(result))
    def test_corrupt_image(self):
        raw,exp=self.bundle([('x',b'y')]);exp['imageId']='sha256:'+'1'*64
        with self.assertRaises(p.Stop):self.inspect(raw,exp)
    def test_unsafe_layer_path(self):
        with self.assertRaises(p.Stop):self.inspect(*self.bundle([('../escape',b'x')]))
    def test_duplicate_outer_entry(self):
        with self.assertRaises(p.Stop):self.inspect(tar_bytes([('manifest.json',b'[]'),('manifest.json',b'[]')]),{'imageId':'sha256:'+'1'*64})
    def test_load_preview_requires_review(self):
        r=self.inspect(*self.bundle([('x',b'y')]))
        with self.assertRaises(p.Stop):archive.load_preview(r,'/tmp/image.tar')
        r.update(sensitiveLayerReviewPassed=True,offHostVerified=True)
        self.assertFalse(archive.load_preview(r,'/tmp/image.tar')['startsContainer'])
    def test_loaded_metadata_requires_exact_layers_and_platform(self):
        exp={'imageId':'sha256:'+'a'*64,'layers':['sha256:'+'b'*64]}
        item={'Id':exp['imageId'],'Architecture':'arm64','Os':'linux','RootFS':{'Layers':exp['layers']}}
        self.assertFalse(archive.verify_loaded_metadata([item],exp)['restoreDrillComplete'])
        item['Architecture']='amd64'
        with self.assertRaises(p.Stop):archive.verify_loaded_metadata([item],exp)
    def test_backup_content_hash_is_not_restore(self):
        with tempfile.TemporaryDirectory() as d:
            files={}
            for suffix in ('.dump','.media.tar.gz'):
                name='kinu-test-20261112T000000Z'+suffix;Path(d,name).write_bytes(b'synthetic')
                files[name]={'bytes':9,'sha256':hashlib.sha256(b'synthetic').hexdigest()}
            report=archive.verify_backup_pair(d,{'files':files})
            self.assertTrue(report['pairContentHashesVerified']);self.assertFalse(report['consistencyVerified'])
            Path(d,next(iter(files))).write_bytes(b'corrupted')
            with self.assertRaises(p.Stop):archive.verify_backup_pair(d,{'files':files})
    def test_backup_different_pairs_rejected(self):
        with self.assertRaises(p.Stop):archive.verify_backup_pair('/tmp',{'files':{
            'kinu-test-one.dump':{},'kinu-test-two.media.tar.gz':{}}})

class SSMTests(unittest.TestCase):
    def test_request_has_fixed_document_host_and_only_ticket(self):
        r=ssm.request_preview('a'*64,'b'*64)
        self.assertEqual(r['InstanceIds'],[p.INSTANCE]);self.assertEqual(list(r['Parameters']),['Ticket'])
        self.assertEqual(r['DocumentVersion'],'1');self.assertNotIn('AWS-RunShellScript',json.dumps(r))
    def test_injection_rejected(self):
        with self.assertRaises(p.Stop):ssm.request_preview('a; touch /tmp/x','b'*64)
    def test_wrong_invocation_stops(self):
        v={'CommandId':'known','InstanceId':'wrong','DocumentName':ssm.DOCUMENT,'PluginName':'publishApproved'}
        with self.assertRaises(p.Stop):ssm.invocation_status(v,'known')

class PackageTests(unittest.TestCase):
    def test_policy_has_fixed_send_scope_and_explicit_read_limit(self):
        v=package.policy();statements=v['permissions']['Statement']
        self.assertEqual(statements[0]['Resource'],[ssm.DOCUMENT_ARN,ssm.INSTANCE_ARN])
        self.assertEqual([s['Action'] for s in statements if s['Resource']=='*'],['ssm:GetCommandInvocation'])
        self.assertTrue(any('no resource-level' in x for x in v['limitations']))
    def test_trust_uses_supported_immutable_conditions(self):
        conditions=package.policy()['trustPolicy']['Statement'][0]['Condition']['StringEquals']
        self.assertEqual(conditions['token.actions.githubusercontent.com:actor_id'],'55948621')
        self.assertEqual(conditions['token.actions.githubusercontent.com:repository_id'],'1410039264')
        self.assertNotIn('token.actions.githubusercontent.com:workflow_ref',conditions)
        self.assertNotIn('token.actions.githubusercontent.com:event_name',conditions)
    def test_document_does_not_expand_ticket_as_shell(self):
        body=ssm.DOCUMENT_BODY
        self.assertEqual(set(body['parameters']),{'Ticket'})
        self.assertEqual(body['parameters']['Ticket']['allowedPattern'],'^[0-9a-f]{64}$')
        self.assertEqual(body['parameters']['Ticket']['interpolationType'],'ENV_VAR')
        self.assertNotIn('{{',json.dumps(body))
        self.assertIn('"$SSM_Ticket"',body['mainSteps'][0]['inputs']['runCommand'][-1])

if __name__=='__main__':unittest.main()
