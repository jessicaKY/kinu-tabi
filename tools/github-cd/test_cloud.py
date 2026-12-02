import base64
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from core import Stop, digest, DOMAINS, ORIGINS, PROJECT, TEAM
from cloud import CloudPublisher, validate_quota
from store import Store, PATH
from run import context
from adapters import Adapters


def quota():
    return dict(checkedAt=1000, storageUsedGB=1.1, storageLimitGB=10, transferUsedGB=36.12,
                transferLimitGB=100, githubComputeUsedUSD=.11, githubComputeLimitUSD=12,
                githubStorageUsedGB=0, githubStorageLimitGB=.5, noPaidOverage=True)


def storage_allowance():
    return dict(sourceCommit='b'*40, maxTotalGB=9, approvedAt=1000, expiresAt=2000,
                approvedBy='jessicaKY', approvalQuote='這次可以允許到9ＧＢ，記續執行')


class Memory:
    def __init__(self):
        self.revision = 0
        self.value = dict(version=1, enabled=True, authority='github', macPublisherEnabled=False,
                         published=dict(deployment='dpl_'+'O'*24, sourceCommit='a'*40, recoveryRequired=False, backendImage='keep'),
                         active=None, history=[], quota=quota(), localRedirectEvidence=dict(verified=True,
                         mode='307-to-canonical-preserve-uri', report='existing-report', reportSha256='e'*64))
        self.fail_write = False
        self.lose_response = False
    def read(self): return copy.deepcopy(self.value), self.revision
    def complete(self, rev, state, completed):
        return self.write(rev, state, 'atomic evidence and state')
    def write(self, rev, value, message):
        if self.fail_write or rev != self.revision: raise Stop('stale')
        self.value = copy.deepcopy(value); self.revision += 1
        if self.lose_response: raise TimeoutError('persisted, response lost')
        return self.revision


class Fake:
    def verify_archive_repository(self): pass
    def __init__(self):
        self.current = 'dpl_'+'O'*24; self.count = 0; self.four = True; self.auto = False
        self.fingerprint = 'f'*64; self.asset_hook = lambda: None; self.timeout = False
        self.archive = True
    def observe(self, request):
        return dict(project=PROJECT, team=TEAM, autoAssignCustomDomains=self.auto,
                    aliases={d:self.current for d in DOMAINS}, candidateReady=True, candidateTarget='production',
                    candidateSha=request['sourceCommit'], candidateBranch='main', candidateDeployment=request['deployment'],
                    mainSha=request['sourceCommit'], ciPassed=True, fingerprint=self.fingerprint,
                    origin='https://kinu-tabi-test.vercel.app')
    def check_assets(self, origin, request, archive): self.asset_hook()
    def archive_location(self, directory): return directory
    def archive_release(self, run, candidate, directory):
        return self.archive_ready(run, candidate)
    def archive_ready(self, run, candidate):
        if not self.archive: raise Stop('archive missing')
        return {'id': 123, 'digest': 'sha256:'+'a'*64}
    def promote(self, deployment):
        self.count += 1; self.current = deployment
        if self.timeout: raise TimeoutError('remote succeeded')
    def keep_manual_publication(self): self.auto = False
    def check_four(self, request, aliases):
        return dict(verificationVersion=2, passed=self.four, failures=[] if self.four else [['file','index.html']],
             sourceCommit=request['sourceCommit'], entries=[
             dict(origin=ORIGINS[0], mode='full-artifact', buildFilesMatched=len(request['files']),
                  routesVerified=sorted(set(['/looks']+request['routes'])), apiHealthy=True, schema=request['schema']),
             dict(origin=ORIGINS[1], mode='deployment-alias', deployment=aliases[DOMAINS[1]], deploymentMatched=True),
             dict(origin=ORIGINS[2], mode='redirect-and-api', redirectVerified=True,
                  redirectPath='/looks?cd-check=redirect', apiHealthy=True, schema=request['schema'])])


class Transactions(unittest.TestCase):
    def setUp(self):
        self.store=Memory(); self.api=Fake(); self.now=1000
        self.cd=CloudPublisher(self.store,self.api,clock=lambda:self.now)
        self.request=dict(owner='github-100',sourceCommit='b'*40,deployment='dpl_'+'N'*24,ciRun=50,ciAttempt=1,
                         files={'index.html':{'bytes':1,'sha256':'d'*64}},routes=['/looks'],schema='0019_image_edits')
        self.run={'id':100,'attempt':1,'actor':'jessicaKY'}
    def ready(self): return self.cd.prepare(self.request,self.run,None)['ticketDigest']
    def test_complete_preserves_backend_and_marks_local_evidence_inherited(self):
        ticket=self.ready(); self.cd.publish(ticket,dict(self.run,id=101)); result=self.cd.finish(ticket)
        self.assertTrue(result['completed']); self.assertEqual(self.api.count,1)
        self.assertFalse(self.store.value['published']['recoveryRequired'])
        self.assertEqual(self.store.value['published']['backendImage'],'keep')
        report=self.store.value['history'][0]['report']; self.assertEqual(len(report['entries']),3)
        self.assertFalse(report['local5173']['testedThisRun'])
    def test_disabled_and_mac_enabled_stop_without_writes(self):
        for changes in ({'enabled':False},{'macPublisherEnabled':True},{'authority':'local'}):
            original=copy.deepcopy(self.store.value); self.store.value.update(changes)
            with self.assertRaises(Stop): self.ready()
            self.store.value=original
        self.assertEqual(self.store.revision,0)
    def test_single_lock_prevents_second_prepare(self):
        self.ready()
        with self.assertRaises(Stop): self.ready()
    def test_recovery_blocks_prepare(self):
        self.store.value['published']['recoveryRequired']=True
        with self.assertRaises(Stop): self.ready()
    def test_stale_quota_blocks_before_lock(self):
        self.now=4601
        with self.assertRaises(Stop): self.ready()
        self.assertIsNone(self.store.value['active'])
    def test_assets_failure_keeps_lock(self):
        self.api.asset_hook=lambda: (_ for _ in ()).throw(Stop('bad bytes'))
        with self.assertRaises(Stop): self.ready()
        self.assertEqual(self.store.value['active']['phase'],'checking')
    def test_wrong_ticket_stops(self):
        self.ready()
        with self.assertRaises(Stop): self.cd.publish('bad',self.run)
        self.assertEqual(self.api.count,0)
    def test_ticket_tamper_stops(self):
        ticket=self.ready(); self.store.value['active']['ticket']['fingerprint']='0'*64
        with self.assertRaises(Stop): self.cd.publish(ticket,self.run)
    def test_missing_archive_stops(self):
        ticket=self.ready();self.api.archive=False
        with self.assertRaises(Stop): self.cd.publish(ticket,self.run)
        self.assertEqual(self.api.count,0)
    def test_alias_and_fingerprint_change_stop(self):
        ticket=self.ready();self.api.fingerprint='e'*64
        with self.assertRaises(Stop):self.cd.publish(ticket,self.run)
        self.api.fingerprint='f'*64;self.api.current='dpl_'+'X'*24
        with self.assertRaises(Stop):self.cd.publish(ticket,self.run)
        self.assertEqual(self.api.count,0)
    def test_expiry_during_download_stops(self):
        ticket=self.ready();self.api.asset_hook=lambda:setattr(self,'now',5000)
        with self.assertRaises(Stop):self.cd.publish(ticket,self.run)
        self.assertEqual(self.api.count,0)
    def test_conflicting_write_never_promotes(self):
        ticket=self.ready();self.api.asset_hook=lambda:setattr(self.store,'revision',self.store.revision+1)
        with self.assertRaises(Stop):self.cd.publish(ticket,self.run)
        self.assertEqual(self.api.count,0)
    def test_lost_intent_response_never_promotes_or_replays(self):
        ticket=self.ready();self.store.lose_response=True
        with self.assertRaises(TimeoutError):self.cd.publish(ticket,self.run)
        self.store.lose_response=False
        with self.assertRaises(Stop):self.cd.publish(ticket,self.run)
        self.assertEqual(self.api.count,0)
        self.assertTrue(self.store.value['published']['recoveryRequired'])
    def test_lost_promotion_response_finish_does_not_resend(self):
        ticket=self.ready();self.api.timeout=True
        with self.assertRaises(TimeoutError):self.cd.publish(ticket,self.run)
        with self.assertRaises(Stop):self.cd.publish(ticket,self.run)
        self.assertTrue(self.cd.finish(ticket)['completed']);self.assertEqual(self.api.count,1)
    def test_failed_verification_leaves_recovery_then_finish_only(self):
        ticket=self.ready();self.cd.publish(ticket,self.run);self.api.four=False
        with self.assertRaises(Stop):self.cd.finish(ticket)
        self.assertTrue(self.store.value['published']['recoveryRequired']);self.api.four=True
        self.cd.finish(ticket);self.assertEqual(self.api.count,1)
    def test_finish_restores_manual_setting_after_platform_promotion(self):
        ticket=self.ready();self.cd.publish(ticket,self.run);self.api.auto=True
        self.assertTrue(self.cd.finish(ticket)['completed'])
        self.assertFalse(self.api.auto);self.assertEqual(self.api.count,1)
    def test_no_local_evidence_cannot_claim_completion(self):
        ticket=self.ready();self.cd.publish(ticket,self.run);self.store.value['localRedirectEvidence']={}
        with self.assertRaises(Stop):self.cd.finish(ticket)
    def test_cancel_before_publish_keeps_cloud(self):
        self.ready();self.assertFalse(self.cd.cancel_before_publish()['cloudDeploymentDeleted'])
        self.assertIsNone(self.store.value['active']);self.assertEqual(self.api.count,0)
    def test_cancel_after_publish_rejected(self):
        ticket=self.ready();self.cd.publish(ticket,self.run)
        with self.assertRaises(Stop):self.cd.cancel_before_publish()
    def test_free_quota_checks(self):
        validate_quota(quota(),1000)
        for changes in ({'storageUsedGB':7.1},{'transferUsedGB':79},{'githubComputeUsedUSD':9},
                        {'githubStorageUsedGB':.395},{'noPaidOverage':False},{'checkedAt':1001},
                        {'storageLimitGB':20},{'storageUsedGB':float('nan')}):
            with self.subTest(changes=changes),self.assertRaises(Stop):validate_quota(dict(quota(),**changes),1000)

    def test_storage_exception_allows_inclusive_9gb_with_reservation_only_for_this_source(self):
        q=dict(quota(),storageUsedGB=8)
        validate_quota(q,1000,storage_allowance=storage_allowance(),source='b'*40)
        for source in (None,'a'*40):
            with self.subTest(source=source),self.assertRaises(Stop):
                validate_quota(q,1000,storage_allowance=storage_allowance(),source=source)
        with self.assertRaises(Stop):validate_quota(q,1000)
        with self.assertRaises(Stop):
            validate_quota(dict(q,storageUsedGB=8.00001),1000,storage_allowance=storage_allowance(),source='b'*40)

    def test_storage_exception_cannot_expand_other_limits_or_fake_plan(self):
        for changes in ({'transferUsedGB':79},{'githubComputeUsedUSD':9},{'githubStorageUsedGB':.395},
                        {'noPaidOverage':False},{'storageLimitGB':11},{'checkedAt':-3000}):
            with self.subTest(changes=changes),self.assertRaises(Stop):
                validate_quota(dict(quota(),storageUsedGB=7.1,**changes),1000,
                               storage_allowance=storage_allowance(),source='b'*40)

    def test_storage_exception_invalid_expired_or_unapproved_stops(self):
        for changes in ({'maxTotalGB':10},{'approvedAt':1001},{'expiresAt':1000},
                        {'expiresAt':87401},{'approvedBy':'other'},{'approvalQuote':''},
                        {'unexpected':True}):
            with self.subTest(changes=changes),self.assertRaises(Stop):
                validate_quota(dict(quota(),storageUsedGB=7.1),1000,
                               storage_allowance=dict(storage_allowance(),**changes),source='b'*40)

    def test_exception_is_ticket_bound_and_consumed_on_complete(self):
        self.store.value['quota']['storageUsedGB']=7.1
        self.store.value['oneTimeStorageAllowance']=storage_allowance()
        ticket=self.ready()
        self.assertEqual(self.store.value['active']['ticket']['storageAllowance'],storage_allowance())
        self.cd.publish(ticket,self.run);self.cd.finish(ticket)
        self.assertNotIn('oneTimeStorageAllowance',self.store.value)
        self.assertEqual(self.store.value['history'][-1]['ticket']['storageAllowance'],storage_allowance())
        with self.assertRaises(Stop):validate_quota(self.store.value['quota'],1000)

    def test_exception_changed_or_expired_after_prepare_never_promotes(self):
        for mode in ('changed','expired','removed'):
            self.setUp();self.store.value['quota']['storageUsedGB']=7.1
            self.store.value['oneTimeStorageAllowance']=storage_allowance();ticket=self.ready()
            if mode=='changed':self.store.value['oneTimeStorageAllowance']['approvalQuote']='different'
            if mode=='expired':self.now=2000
            if mode=='removed':self.store.value.pop('oneTimeStorageAllowance')
            with self.subTest(mode=mode),self.assertRaises(Stop):self.cd.publish(ticket,self.run)
            self.assertEqual(self.api.count,0)


class Boundaries(unittest.TestCase):
    def test_auto_assignment_repair_is_fixed_project_false_only(self):
        adapter=Adapters('.',{},'.','.')
        project=dict(id=PROJECT,accountId=TEAM,autoAssignCustomDomains=True)
        with patch.object(adapter,'vercel',side_effect=[project,dict(project,autoAssignCustomDomains=False)]), \
             patch.object(adapter,'token',return_value='fake-token'),patch('adapters.request') as request:
            adapter.keep_manual_publication()
            self.assertEqual(request.call_count,1)
            self.assertEqual(request.call_args.kwargs['method'],'PATCH')
            self.assertEqual(json.loads(request.call_args.kwargs['data']),{'autoAssignCustomDomains':False})
            self.assertEqual(request.call_args.args[0],'https://api.vercel.com/v9/projects/'+PROJECT+'?teamId='+TEAM)
    def test_auto_assignment_unknown_is_not_silently_changed(self):
        adapter=Adapters('.',{},'.','.')
        with patch.object(adapter,'vercel',return_value=dict(id=PROJECT,accountId=TEAM)), \
             patch('adapters.request') as request,self.assertRaises(Stop):
            adapter.keep_manual_publication()
        request.assert_not_called()
    def test_event_actor_branch_and_rerun_guard(self):
        env=dict(GITHUB_ACTIONS='true',GITHUB_EVENT_NAME='workflow_dispatch',GITHUB_REPOSITORY='jessicaKY/kinu-tabi',
                 GITHUB_REF='refs/heads/main',GITHUB_ACTOR='jessicaKY',GITHUB_TRIGGERING_ACTOR='jessicaKY',
                 GITHUB_RUN_ATTEMPT='1',GITHUB_RUN_ID='123',INPUT_CONFIRM='true')
        self.assertEqual(context(env)['id'],123)
        for key,value in [('GITHUB_REF','refs/heads/ci/test'),('GITHUB_EVENT_NAME','push'),('GITHUB_ACTOR','other'),
                          ('GITHUB_TRIGGERING_ACTOR','other'),('GITHUB_RUN_ATTEMPT','2'),('INPUT_CONFIRM','false')]:
            with self.subTest(key=key),self.assertRaises(Stop):context(dict(env,**{key:value}))
    def test_store_cas_fixed_path_and_branch(self):
        s=Store('fake-not-used');state={'safe':'metadata'}
        with patch.object(s,'api',return_value={'content':{'path':PATH,'sha':'b'*40}}) as api:
            self.assertEqual(s.write('a'*40,state,'update'),'b'*40)
            body=api.call_args.args[0];self.assertEqual(body['sha'],'a'*40);self.assertEqual(body['branch'],'cd/state')
            self.assertEqual(json.loads(base64.b64decode(body['content'])),state)
        with self.assertRaises(Stop):s.write('bad',state,'update')
    def test_store_read_rejects_wrong_path_or_symlink(self):
        s=Store('fake-not-used')
        for response in ({'type':'symlink','path':PATH},{'type':'file','path':'other'}):
            with patch.object(s,'api',return_value=response),self.assertRaises(Stop):s.read()
    def test_credentials_are_not_in_workflow_test_step(self):
        workflow=(Path(__file__).parent/'frontend-cd.yml').read_text()
        self.assertIn('cancel-in-progress: false',workflow)
        self.assertIn('persist-credentials: false',workflow)
        self.assertNotIn('environment:',workflow)
        self.assertNotIn('pull_request_target',workflow)
        self.assertNotIn('self-hosted',workflow)
        self.assertNotIn('${{ inputs.',workflow.split('run: python3')[1].split('- name:')[0])


if __name__=='__main__':unittest.main()
