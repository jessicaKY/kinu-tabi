"""Focused offline boundary checks. All provider/host commands are fakes."""
import copy, hashlib, json, sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT=Path(__file__).resolve().parents[2]
SERVICES=ROOT/'tools/github-services'
for p in (SERVICES,SERVICES/'offline-release',SERVICES/'cohost-release',SERVICES/'api-release',
          SERVICES/'worker-release',SERVICES/'aws-preparation',ROOT/'tools/github-cd'):
    sys.path.insert(0,str(p))
from common import digest
import cohost_plan as cp, cohost_request as cr, cohost_driver, cohost_host, database_binding as db
import service_controller, service_release, cohost_runner, remote_evidence, ssm_contract
from aws_transport import AwsServiceIO

NOW=1000
CID='01234567-1234-1234-1234-123456789abc'


def plan():
    baseline={r:{'containerId':format(i+1,'064x'),'imageId':'sha256:'+format(i+10,'064x'),
        'configurationSha256':format(i+20,'064x'),'composeFiles':{'/opt/kinu/compose.yaml':'a'*64},
        'composeOrder':['/opt/kinu/compose.yaml'],'startedAt':'2026-12-11T00:00:00Z','restarts':0}
        for i,r in enumerate(cp.ROLES)}
    target={'mode':'local-unix','bindingSha256':'b'*64,'poolSourceSha256':cp.POOL_SOURCE_SHA256,
        'overlaySha256':'c'*64,'appSecretVersionId':'d'*64,'services':{
        r:{'imageId':'sha256:'+format(i+40,'064x'),'configurationSha256':format(i+50,'064x'),
           'sourceMapSha256':format(i+60,'064x'),'markerSha256':format(i+70,'064x')}
        for i,r in enumerate(cp.ROLES)}}
    return {'version':1,'sourceCommit':'a'*40,'createdAt':NOW,'expiresAt':NOW+3600,
        'instance':cp.INSTANCE,'region':cp.REGION,'sourceDatabase':cp.SOURCE_DATABASE,'schema':cp.SCHEMA,
        'baseline':baseline,'target':target,'package':{'sha256':'e'*64},
        'maintenanceApproved':True,'preservePendingRecords':True}


def state(p):
    op=cp.operation(p,NOW)
    release={'version':1,'sourceCommit':p['sourceCommit'],'baselineSha256':digest({}),
        'createdAt':NOW,'expiresAt':p['expiresAt'],'operations':[op],
        'evidence':{k:'f'*64 for k in service_controller.PREFLIGHT}}
    ticket=digest(release);ctx=cr.context(op,p,ticket,NOW)
    return {'authority':'github','enabled':True,'macPublisherEnabled':False,'published':{},'active':{
        'ticket':ticket,'phase':'services-requested','plan':release,'publishedBefore':{},'index':0,'results':[],
        'operation':op,'hostContext':ctx,'requestedAt':NOW,'requestSha256':digest(cr.request(ctx))}},ctx


def complete_facts(p,s,ctx):
    return {'version':1,'kind':'cohost-final','ticket':s['active']['ticket'],'requestTicket':digest(ctx),
        'resultId':CID,'hostReceiptSha256':'1'*64,'identity':cp.candidate(p),
        'configurationSha256':digest(p['target']),'bindingSha256':p['target']['bindingSha256'],
        'appSecretVersionId':p['target']['appSecretVersionId'],'secretPromoted':True,
        'backupCipherSha256':'2'*64,'backupKey':'backups/kinu-local-full-20261211T000000Z-1234abcd.tar.age',
        'ownerRestoreVerified':True,'restoreEvidenceSha256':'3'*64,'websiteAccepted':True,
        'websiteEvidenceSha256':'4'*64,'pendingRecordsPreserved':True,'rdsPreserved':True,
        'ownerRestoreMode':'owner-mac-tool-rehearsal','websiteVerificationMode':'tool-verification',
        'humanAcceptanceConfirmed':False}


class TypedBoundaryTests(unittest.TestCase):
    def test_ticket_cannot_change_scope_role_config_or_pending_policy(self):
        p=plan();s,ctx=state(p);cr.verify(s,ctx,digest(ctx),NOW)
        mutations=[lambda p:p.update(instance='i-other'),lambda p:p.update(sourceDatabase='other'),
            lambda p:p.update(preservePendingRecords=False),lambda p:p['target'].update(mode='tcp'),
            lambda p:p['target'].update(appSecretVersionId='AWSCURRENT'),
            lambda p:p['baseline'].pop('try-on-worker')]
        for mutation in mutations:
            changed=copy.deepcopy(p);mutation(changed)
            with self.subTest(mutation=mutations.index(mutation)),self.assertRaises((ValueError,KeyError)):
                cp.validate(changed,NOW)
        for mutate in (lambda s:s['active'].update(phase='awaiting-cohost-final'),
                       lambda s:s['published'].update(databaseMode='local-unix'),
                       lambda s:s['active']['hostContext']['cohostPlan']['target'].update(bindingSha256='0'*64)):
            changed=copy.deepcopy(s);mutate(changed)
            with self.assertRaises(ValueError):cr.verify(changed,ctx,digest(ctx),NOW)

    def test_real_transport_uses_fixed_ticket_once_and_rejects_redispatch(self):
        p=plan();s,ctx=state(p);store=Mock();store.read.return_value=(s,'revision')
        io=AwsServiceIO(Mock(),store,clock=lambda:NOW)
        request=cr.request(ctx)
        io.call=Mock(return_value={'Command':{'CommandId':CID,'InstanceIds':[cp.INSTANCE],
            'DocumentName':ssm_contract.DOCUMENT,'DocumentVersion':'2','Parameters':{'Ticket':[digest(ctx)]}}})
        io.send_ssm(request);io.call.assert_called_once()
        s['active']['phase']='services-sent'
        with self.assertRaises(ValueError):io.send_ssm(request)
        self.assertEqual(io.call.call_count,1)

    def test_controller_never_mixes_migration_with_image_operations_or_rolls_back_data(self):
        p=plan();s,_=state(p);service_controller.validate(s['active']['plan'],NOW)
        mixed=copy.deepcopy(s['active']['plan']);mixed['operations'].append(copy.deepcopy(mixed['operations'][0]))
        mixed['operations'][1]['id']='second'
        with self.assertRaises(ValueError):service_controller.validate(mixed,NOW)
        active=dict(s['active'],phase='services-recovery-required')
        evidence={k:True for k in ('schemaUnchanged','previousCompatible','previousRestoreVerified',
                                   'newWritesPreserved','externalOutcomesKnown')}
        evidence['reportSha256']='9'*64
        with self.assertRaises(ValueError):service_controller.rollback_candidate(active,{},evidence,
            {'ticket':active['ticket'],'actor':'jessicaKY','softwareRollbackAllowed':True})

    def test_incomplete_or_human_impersonated_final_evidence_is_rejected(self):
        p=plan();s,ctx=state(p);f=complete_facts(p,s,ctx);cp.validate_final(f)
        record={'version':1,'kind':'final','subject':s['active']['ticket'],'sourceCommit':p['sourceCommit'],
                'checkedAt':NOW,'collectorSha256':'6'*64,'facts':f}
        remote_evidence.checked_record(record)
        for key,value in [('secretPromoted',False),('ownerRestoreVerified',False),
                          ('humanAcceptanceConfirmed',True),('websiteVerificationMode','human-approved'),
                          ('pendingRecordsPreserved',1)]:
            bad=copy.deepcopy(f);bad[key]=value
            with self.subTest(key=key),self.assertRaises(ValueError):cp.validate_final(bad)
        proof=dict(cp.expected(p),backupCreated=True,backupCipherSha256='2'*64,backupKey=f['backupKey'])
        proof['dataMatched']=1
        with self.assertRaises(ValueError):cp.validate_result(p,proof)

    def test_actual_service_router_uses_cohost_ticket_not_selected_other_target(self):
        p=plan();s,_=state(p);store=Mock();store.read.return_value=(s,'r')
        cfg={'releaseType':'selectable','releases':{k:{'releaseType':k,'frontendSource':'published-before'}
             for k in ('workers','mcp','cohost')}}
        env={'GH_TOKEN':'synthetic-unusable','INPUT_ACTION':'執行已核准批次','INPUT_TARGET':'workers',
             'INPUT_TICKET':s['active']['ticket'],'INPUT_CONFIRM':'true'}
        api=Mock(return_value={'object':{'sha':p['sourceCommit']}})
        with patch.object(service_release.service_identity,'context',return_value={'sourceCommit':p['sourceCommit']}),\
             patch.object(service_release,'SharedStore',return_value=store),\
             patch.object(cohost_runner,'run',return_value={'routed':'cohost'}) as run:
            result=service_release.run(env,clock=lambda:NOW,api=api,config=cfg,policy={})
        self.assertEqual(result,{'routed':'cohost'});self.assertEqual(run.call_args.args[5],cfg['releases']['cohost'])


class WriteCutoffTests(unittest.TestCase):
    def host(self,p):
        h=Mock();h.verify_resumed.return_value=cp.expected(p)
        h.create_backup.return_value={'backupCipherSha256':'2'*64,
            'backupKey':'backups/kinu-local-full-20261211T000000Z-1234abcd.tar.age'}
        return h

    def test_failed_final_restore_or_durable_barrier_never_starts_apps(self):
        p=plan();h=self.host(p);h.verify_restored.side_effect=ValueError('snapshot mismatch')
        with self.assertRaises(ValueError):cp.migrate(p,h,Mock(),NOW)
        h.switch_bindings.assert_not_called();h.activate_services.assert_not_called()
        h=self.host(p)
        def journal(phase,data):
            if phase=='writes-may-have-started':raise OSError('simulated fsync failure')
        with self.assertRaises(OSError):cp.migrate(p,h,journal,NOW)
        h.activate_services.assert_not_called();h.resume_writers.assert_not_called();h.create_backup.assert_not_called()

    def test_single_barrier_precedes_activation_and_failure_does_not_resume(self):
        p=plan();events=[];h=self.host(p)
        h.activate_services.side_effect=lambda p:events.append('activate')
        h.verify_candidate.side_effect=ValueError('target mismatch')
        with self.assertRaises(ValueError):cp.migrate(p,h,lambda phase,data:events.append(phase),NOW)
        self.assertLess(events.index('writes-may-have-started'),events.index('activate'))
        self.assertEqual(events.count('writes-may-have-started'),1)
        h.resume_writers.assert_not_called();h.create_backup.assert_not_called()

    def test_host_uses_durable_marker_before_any_compose_up(self):
        p=plan();h=cohost_host.CohostHost(p,{},None,'/private/tmp/unused-cohost-test',Mock(),clock=lambda:NOW)
        h.authority=Mock();h.command=Mock()
        with patch.object(cohost_host,'atomic',side_effect=OSError('simulated fsync failure')):
            with self.assertRaises(OSError):h.activate_services(p)
        h.command.assert_not_called()

    def test_persisted_pending_is_preserved_while_uncertain_active_fence_blocks(self):
        p=plan();h=cohost_host.CohostHost(p,{},None,'/private/tmp/unused-cohost-test',Mock(),clock=lambda:NOW)
        h.original={r:{'Id':p['baseline'][r]['containerId']} for r in cp.ROLES};h.authority=Mock()
        h.run=Mock(return_value=SimpleNamespace(returncode=0,stdout=b'Application shutdown complete.\nFinished server process [1]',stderr=b''))
        pending={'schema':cp.SCHEMA,'payments':2,'refunds':1,'mail':0,'try_on':0}
        commands=[]
        def command(args,*a,**k):
            commands.append(args)
            return json.dumps(pending).encode() if args[:2]==['docker','exec'] else b''
        h.command=command;f=Mock();f.snapshot.return_value={'activeWork':0,'uncertainWork':0};h.fence=Mock(return_value=f)
        h.drain_writers(p)
        stops=[a for a in commands if a[:2]==['docker','stop']]
        self.assertEqual(len(stops),5);self.assertFalse(any('KILL' in a for a in stops))
        h.journal.assert_called_with('persisted-workflows-preserved',pending)
        commands.clear();f.snapshot.return_value={'activeWork':0,'uncertainWork':1}
        with self.assertRaises(ValueError):h.drain_writers(p)
        self.assertEqual(len([a for a in commands if a[:2]==['docker','stop']]),1)


class BindingTests(unittest.TestCase):
    def setUp(self):
        self.password='synthetic-password-only-'+('x'*40)
        self.files={p:b'reviewed synthetic bytes' for p in db.REQUIRED_FILES}
        self.contract={'version':1,'mode':'local-unix','migrationId':'1'*64,
            'appPasswordSha256':hashlib.sha256(self.password.encode()).hexdigest(),
            'poolDatabaseSourceSha256':cp.POOL_SOURCE_SHA256,
            'protectedFiles':{p:hashlib.sha256(v).hexdigest() for p,v in self.files.items()}}
        raw=json.dumps(self.contract,sort_keys=True).encode();self.files[db.PATH]=raw
        self.pin=hashlib.sha256(raw).hexdigest();self.image='sha256:'+'2'*64;self.map='3'*64
        self.files[db.RECEIPTS+self.image[7:]+'.json']=json.dumps({'version':1,'imageId':self.image,
            'roles':list(cp.ROLES),'sourceMapSha256':self.map,'databaseSourceSha256':cp.POOL_SOURCE_SHA256}).encode()
        def read(path,*_):
            if str(path) not in self.files:raise FileNotFoundError('synthetic missing protected material')
            return self.files[str(path)]
        self.read=read;self.binding=db.DatabaseBinding({'databaseBindingSha256':self.pin},read)

    def service(self,role):
        return {'image':self.image,'environment':{'KINUTABI_DATABASE_MODE':'local-unix','DB_HOST':db.SOCKET_TARGET,
            'DB_PORT':'5432','POSTGRES_DB':'kinu_test','POSTGRES_USER':'kinuapp','DATABASE_URL':'',
            'PGSSLMODE':'disable','PGSSLROOTCERT':'','PGAPPNAME':'kinu-'+role,
            'DB_POOL_SIZE':'6' if role=='api' else '2','DB_MAX_OVERFLOW':'2' if role=='api' else '0',
            'DB_POOL_TIMEOUT':'10','POSTGRES_PASSWORD':self.password},
            'volumes':[{'type':'bind','source':db.SOCKET_SOURCE,'target':db.SOCKET_TARGET,'read_only':True}]}

    def test_five_roles_accept_only_current_socket_pool_and_secret(self):
        for role in cp.ROLES:self.binding.rendered(role,self.service(role),self.map)
        mutations=[lambda s:s['environment'].update(DB_HOST='old-rds.example.invalid'),
            lambda s:s['environment'].pop('KINUTABI_DATABASE_MODE'),lambda s:s['environment'].update(DATABASE_URL='postgresql://unused'),
            lambda s:s['environment'].update(DB_MAX_OVERFLOW='10'),lambda s:s['environment'].update(POSTGRES_PASSWORD='invalid'),
            lambda s:s['volumes'][0].update(read_only=False),lambda s:s['volumes'].append(
                {'type':'bind','source':'/opt/kinu','target':'/host','read_only':True})]
        for mutation in mutations:
            s=self.service('api');mutation(s)
            with self.subTest(case=mutations.index(mutation)),self.assertRaises(ValueError):self.binding.rendered('api',s,self.map)

    def test_missing_authority_backup_drift_and_legacy_image_never_fall_back(self):
        with self.assertRaises(ValueError):db.DatabaseBinding({},self.read)
        self.files['/opt/kinu/ops/backup-local-postgres.py']=b'old RDS backup'
        with self.assertRaises(ValueError):self.binding.rendered('api',self.service('api'),self.map)
        self.files['/opt/kinu/ops/backup-local-postgres.py']=b'reviewed synthetic bytes'
        del self.files[db.RECEIPTS+self.image[7:]+'.json']
        with self.assertRaises(FileNotFoundError):self.binding.rendered('api',self.service('api'),self.map)
        self.files.pop(db.PATH)
        legacy=db.DatabaseBinding({},self.read)
        with self.assertRaises(ValueError):legacy.rendered('api',self.service('api'),self.map)


if __name__=='__main__':unittest.main()
