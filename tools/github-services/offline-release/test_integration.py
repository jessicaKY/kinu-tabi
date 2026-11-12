"""Local protocol integration: real candidate components, fake GitHub/GCP/SSM."""
import base64
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from common import Stop, digest
from evidence_store import EvidenceStore, canonical, receipt
from shared_store import SharedStore, PREFIX, BRANCH, STATE, blob_sha
from service_controller import Controller, subject, rollback_candidate
from provider_adapter import ProviderDriver
from test_offline_release import mcp_fixture, aws_fixture
import mcp_plan
import release_plan
import ssm_contract
import host_authority


class FakeGit:
    def __init__(self, state):
        self.files = {STATE: canonical(state)}
        self.head = '1' * 40
        self.snapshots = {self.head: copy.deepcopy(self.files)}
        self.trees, self.commits, self.calls = {}, {}, []
        self.serial = 1
        self.conflict_before_ref = False
        self.timeout_after_ref = False

    def new_id(self):
        self.serial += 1
        return format(self.serial, '040x')

    def advance(self, files):
        self.head = self.new_id(); self.files = copy.deepcopy(files)
        self.snapshots[self.head] = copy.deepcopy(files)

    def __call__(self, method, path, body):
        self.calls.append((method, path, copy.deepcopy(body)))
        assert path.startswith(PREFIX)
        tail = path[len(PREFIX):]
        if method == 'GET' and tail.startswith('contents/' + STATE + '?ref='):
            ref = tail.split('?ref=')[1]
            files = self.files if ref == 'cd%2Fstate' else self.snapshots[ref]
            raw = files[STATE]
            return {'type': 'file', 'path': STATE, 'encoding': 'base64',
                    'content': base64.b64encode(raw).decode(), 'sha': blob_sha(raw)}
        if method == 'PUT' and tail == 'contents/' + STATE:
            assert body['branch'] == BRANCH
            if body['sha'] != blob_sha(self.files[STATE]): raise Stop('CAS conflict')
            raw = base64.b64decode(body['content'])
            self.advance(dict(self.files, **{STATE: raw}))
            return {'content': {'path': STATE, 'sha': blob_sha(raw)}}
        if method == 'GET' and tail == 'git/ref/heads/' + BRANCH:
            return {'object': {'sha': self.head}}
        if method == 'GET' and tail.startswith('git/commits/'):
            return {'tree': {'sha': tail.split('/')[-1]}}
        if method == 'POST' and tail == 'git/trees':
            files = copy.deepcopy(self.snapshots[body['base_tree']])
            for item in body['tree']:
                assert item['mode'] == '100644' and item['type'] == 'blob'
                files[item['path']] = item['content'].encode()
            key = self.new_id(); self.trees[key] = files
            return {'sha': key}
        if method == 'POST' and tail == 'git/commits':
            key = self.new_id(); self.commits[key] = copy.deepcopy(body)
            return {'sha': key}
        if method == 'PATCH' and tail == 'git/refs/heads/' + BRANCH:
            assert body['force'] is False
            if self.conflict_before_ref:
                self.conflict_before_ref = False
                self.advance(self.files)
            commit = self.commits[body['sha']]
            if commit['parents'] != [self.head]: raise Stop('non-fast-forward')
            self.head = body['sha']; self.files = copy.deepcopy(self.trees[commit['tree']])
            self.snapshots[self.head] = copy.deepcopy(self.files)
            if self.timeout_after_ref: raise TimeoutError('response lost after atomic commit')
            return {'object': {'sha': self.head}}
        raise AssertionError((method, tail))


class FakeProviders:
    def __init__(self, mcp_before, mcp_compiled, aws_context):
        self.mcp = copy.deepcopy(mcp_before); self.compiled = mcp_compiled
        self.aws_context = aws_context; self.aws_updated = False
        self.sends = []; self.status = 'success'; self.fail_send = False
        self.command_id = '00000000-1111-2222-3333-444444444444'
        self.batch_ticket = None
        self.raw_secret = 'synthetic-config-value-never-archive'
        # Fixture contains no real credentials. Verify raw config isn't archived.
        self.calls = []

    def observe_mcp(self): return copy.deepcopy(self.mcp)

    def patch_mcp(self, request):
        self.sends.append(('mcp', copy.deepcopy(request)))
        assert request['body']['etag'] == self.mcp['etag']
        if 'template' in request['body']:
            self.mcp['template'] = copy.deepcopy(request['body']['template'])
            rev = self.mcp['template']['revision']
            self.mcp['latestReadyRevision'] = self.mcp['latestCreatedRevision'] = mcp_plan.SERVICE + '/revisions/' + rev
        self.mcp['traffic'] = copy.deepcopy(request['body']['traffic'])
        self.mcp['trafficStatuses'] = copy.deepcopy(self.mcp['traffic'])
        number = str(int(self.mcp['generation']) + 1)
        self.mcp.update(generation=number, observedGeneration=number, etag='etag-' + number)
        if self.fail_send: raise TimeoutError('simulated lost provider response')
        return {'name': 'projects/' + mcp_plan.PROJECT + '/locations/asia-east1/operations/op' + str(len(self.sends))}

    def get_mcp_operation(self, result_id):
        result = {'name': result_id, 'done': self.status != 'pending'}
        if self.status == 'failed': result['error'] = {'code': 13}
        return result

    def probe_mcp(self, c, now):
        return {'ticket': c['ticket'], 'revision': c['candidateRevision'], 'image': c['candidateImage'],
                'checkedAt': now, 'passed': True, 'reportSha256': 'e' * 64, 'sideEffectsDisabled': True}

    def observe_host(self, service):
        ctx = self.aws_context
        c = release_plan.compile_plan(ctx['plan'], ctx['baseline'], 200)
        selected = {'imageId': c['candidateImage'] if self.aws_updated else c['expectedImage'],
                    'running': True, 'configFiles': c['configFiles'], 'candidateImageId': c['candidateImage'],
                    'candidateArchitecture': 'arm64',
                    'composeFiles': list(c['configFiles']) + ([c['directory'] + '/release.json'] if self.aws_updated else [])}
        return {'selected': selected, 'safety': ctx['safety'], 'executorSha256': ctx['executorSha256'],
                'documentSha256': ctx['documentSha256'], 'sharedLockTicketVerified': self.batch_ticket,
                'approvedBundleTicket': c['ticket'],
                'others': ctx['otherServices'], 'schema': release_plan.SCHEMA, 'health': 'healthy', 'fenceHeld': True}

    def send_ssm(self, request):
        assert request['InstanceIds'] == [release_plan.INSTANCE] and list(request['Parameters']) == ['Ticket']
        self.sends.append(('aws', copy.deepcopy(request))); self.aws_updated = True
        if self.fail_send: raise TimeoutError('simulated lost AWS response')
        return {'Command': {'CommandId': self.command_id}}

    def get_ssm(self, result_id):
        return {'CommandId': result_id, 'InstanceId': release_plan.INSTANCE, 'DocumentName': ssm_contract.DOCUMENT,
                'PluginName': 'publishApproved', 'Status': {'success': 'Success', 'failed': 'Failed', 'pending': 'InProgress'}[self.status],
                'ResponseCode': 0 if self.status == 'success' else -1}


class Harness:
    def __init__(self, directory):
        self.evidence = EvidenceStore(directory); self.collector = 'a' * 64
        self.trusted = {k: self.collector for k in ('ci', 'quota', 'archives', 'compatibility', 'operation', 'final')}
        mp, before, compiled, _, _ = mcp_fixture()
        # Add a synthetic runtime value; it must stay out of shared state/archive.
        before['template']['containers'][0]['env'] = [{'name': 'EXAMPLE', 'value': 'synthetic-config-value-never-archive'}]
        mp['baselineSha256'] = digest(before); compiled = mcp_plan.compile_candidate(mp, before, 150)
        ap, ab, safety = aws_fixture('api')
        safety['checkedAt'] = safety['quiescence']['checkedAt'] = 250
        aws_context = {'plan': ap, 'baseline': ab, 'safety': safety, 'executorSha256': 'd' * 64,
                       'documentSha256': 'e' * 64, 'otherServices': {'worker': {'imageId': 'unchanged'}}}
        mcp_ops = [{'id': kind, 'service': 'mcp', 'kind': kind,
                    'candidate': {'image': compiled['candidateImage'], 'revision': compiled['candidateRevision']},
                    'previous': {'image': before['template']['containers'][0]['image'], 'revision': compiled['previousRevision']},
                    'configurationSha256': compiled['protectedSha256']} for kind in ('stage', 'promote')]
        ac = release_plan.compile_plan(ap, ab, 200)
        aws_op = {'id': 'api', 'service': 'api', 'kind': 'replace', 'candidate': {'imageId': ac['candidateImage']},
                  'previous': {'imageId': ac['expectedImage']}, 'configurationSha256': digest(ac['configFiles'])}
        self.ops = mcp_ops + [aws_op]
        contexts = {op['id']: {'intentSha256': digest(op), 'compiled': compiled, 'plan': mp} for op in mcp_ops}
        contexts['api'] = dict(aws_context, intentSha256=digest(aws_op))
        self.io = FakeProviders(before, compiled, aws_context)
        self.published = {'sourceCommit': 'f' * 40, 'recoveryRequired': False,
                          'mcpDeployment': copy.deepcopy(mcp_ops[0]['previous']), 'backendImage': 'old-tag'}
        self.git = FakeGit({'authority': 'github', 'enabled': True, 'macPublisherEnabled': False,
                            'active': None, 'published': self.published})
        self.store = SharedStore(self.git)
        self.plan = {'version': 1, 'sourceCommit': 'c' * 40, 'baselineSha256': digest(self.published),
                     'createdAt': 100, 'expiresAt': 1000, 'operations': self.ops, 'evidence': {}}
        facts = {'ci': {'sourceCommit': 'c' * 40, 'runId': 123, 'attempt': 1, 'conclusion': 'success'},
                 'quota': {'withinBudget': True, 'paidOverageAllowed': False},
                 'archives': {'subject': subject(self.plan), 'candidateSaved': True, 'previousSaved': True,
                              'restoreVerified': True, 'sensitiveReviewPassed': True},
                 'compatibility': {'schema': '0019_image_edits', 'changesDatabase': False,
                                   'backwardCompatible': True, 'order': [op['id'] for op in self.ops]}}
        self.plan['evidence'] = {kind: self.evidence.put(receipt(kind, subject(self.plan), 'c' * 40, 150, self.collector, fact))
                                 for kind, fact in facts.items()}
        self.driver = ProviderDriver(contexts, self.io, self.evidence, 'c' * 40, self.collector)
        self.controller = Controller(self.store, self.evidence, self.driver, self.trusted)
        self.ticket = self.controller.prepare(self.plan, 150)
        self.io.batch_ticket = self.ticket
        self.approval = {'ticket': self.ticket, 'actor': 'jessicaKY', 'confirmed': True, 'expiresAt': 900}

    def run_operations(self):
        for now in (200, 230, 260):
            self.controller.dispatch(self.ticket, self.approval, now)
            self.controller.inspect(self.ticket, now + 10)

    def final_key(self):
        origins = ('https://www.jessicakylin.com', 'https://kinu-tabi.vercel.app',
                   'https://43.213.13.28', 'http://127.0.0.1:5173')
        facts = {'verificationVersion': 2, 'passed': True, 'sourceArchived': True, 'artifactsArchived': True, 'resumeVerified': True,
                 'unchangedBusinessEvidenceReused': True,
                 'entries': {o: {'passed': True, 'testedThisRun': o in (origins[0], origins[2]),
                                'reportSha256': 'b' * 64} for o in origins}}
        for origin, mode, fields in zip(origins,
            ('full-artifact', 'deployment-alias', 'redirect-and-api', 'inherited-redirect'),
            ('artifactVerified routesVerified apiHealthy', 'platformVerified sameDeployment',
             'redirectVerified directApiHealthy noRedirectFollow',
             'configurationUnchanged inheritedEvidenceVerified')):
            facts['entries'][origin].update(mode=mode, **{key: True for key in fields.split()})
        return self.evidence.put(receipt('final', self.ticket, 'c' * 40, 280, self.collector, facts))


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.h = Harness(self.temp.name)

    def test_complete_mcp_and_api_share_lock_and_archive_atomically(self):
        h = self.h; h.run_operations(); commit = h.controller.complete(h.ticket, h.final_key(), 290)
        state, _ = h.store.read()
        self.assertIsNone(state['active']); self.assertEqual(commit, h.git.head)
        self.assertEqual(state['published']['sourceCommit'], 'f' * 40)
        self.assertEqual(state['published']['backendImage'], h.ops[-1]['candidate']['imageId'])
        self.assertEqual(state['published']['mcpDeployment']['image'], h.ops[0]['candidate']['image'])
        self.assertEqual(len(h.io.sends), 3)
        self.assertGreater(len(h.git.files), 7)
        joined = b''.join(h.git.files.values())
        self.assertNotIn(b'synthetic-config-value-never-archive', joined)
        self.assertTrue(all('/main' not in path for _, path, _ in h.git.calls))
        self.assertTrue(all(body.get('force') is False for method, _, body in h.git.calls if method == 'PATCH'))

    def test_provider_response_loss_persists_intent_and_blocks_resend(self):
        h = self.h; h.io.fail_send = True
        with self.assertRaises(TimeoutError): h.controller.dispatch(h.ticket, h.approval, 200)
        with self.assertRaises(Stop): h.controller.dispatch(h.ticket, h.approval, 201)
        state, _ = h.store.read()
        self.assertEqual(state['active']['phase'], 'services-requested'); self.assertEqual(len(h.io.sends), 1)

    def test_ref_conflict_retains_lock_and_no_repeat_provider_call(self):
        h = self.h; h.run_operations(); h.git.conflict_before_ref = True
        with self.assertRaises(Stop): h.controller.complete(h.ticket, h.final_key(), 290)
        state, _ = h.store.read(); self.assertIsNotNone(state['active'])
        self.assertEqual(state['published'], h.published)
        self.assertEqual(len(h.io.sends), 3)

    def test_lost_commit_response_inspect_finds_completion(self):
        h = self.h; h.run_operations(); h.git.timeout_after_ref = True
        with self.assertRaises(TimeoutError): h.controller.complete(h.ticket, h.final_key(), 290)
        state, _ = h.store.read(); self.assertIsNone(state['active'])
        self.assertEqual(state['serviceHistory'][-1]['ticket'], h.ticket)
        with self.assertRaises(Stop): h.controller.dispatch(h.ticket, h.approval, 300)
        self.assertEqual(len(h.io.sends), 3)

    def test_stale_shared_state_put_cannot_overwrite_new_owner(self):
        h = self.h; before, rev = h.store.read()
        changed = copy.deepcopy(before); changed['active']['extra'] = 'other-transition'
        h.store.write(rev, changed)
        with self.assertRaises(Stop): h.store.write(rev, before)

    def test_failed_operation_retains_recovery_and_rejects_next_service(self):
        h = self.h; h.controller.dispatch(h.ticket, h.approval, 200); h.io.status = 'failed'
        h.controller.inspect(h.ticket, 210)
        state, _ = h.store.read()
        self.assertTrue(state['published']['recoveryRequired'])
        with self.assertRaises(Stop): h.controller.dispatch(h.ticket, h.approval, 230)
        self.assertEqual(len(h.io.sends), 1)

    def test_pending_operation_does_not_advance(self):
        h = self.h; h.controller.dispatch(h.ticket, h.approval, 200); h.io.status = 'pending'
        self.assertEqual(h.controller.inspect(h.ticket, 210), 'pending')
        with self.assertRaises(Stop): h.controller.dispatch(h.ticket, h.approval, 230)

    def test_wrong_actor_and_untrusted_receipt_prevent_send(self):
        h = self.h
        with self.assertRaises(Stop): h.controller.dispatch(h.ticket, dict(h.approval, actor='other'), 200)
        h.controller.trusted['ci'] = 'b' * 64
        with self.assertRaises(Stop): h.controller.dispatch(h.ticket, h.approval, 200)
        self.assertEqual(h.io.sends, [])

    def test_modified_evidence_bytes_prevent_send(self):
        h = self.h; key = h.plan['evidence']['archives']
        Path(self.temp.name, key + '.json').write_text('{}')
        with self.assertRaises(Stop): h.controller.dispatch(h.ticket, h.approval, 200)
        self.assertEqual(h.io.sends, [])

    def test_receipt_cannot_smuggle_raw_configuration_into_archive(self):
        h = self.h; key = h.plan['evidence']['archives']; r = h.evidence.get(key)
        r['facts']['rawSecret'] = 'synthetic-must-not-archive'
        modified = copy.deepcopy(h.plan)
        modified['evidence']['archives'] = h.evidence.put(r)
        with self.assertRaises(Stop): h.controller.preflight(modified, 200)

    def test_mcp_config_drift_stops_before_next_patch(self):
        h = self.h; h.controller.dispatch(h.ticket, h.approval, 200); h.controller.inspect(h.ticket, 210)
        h.io.mcp['template']['timeout'] = '999s'
        with self.assertRaises(Stop): h.controller.dispatch(h.ticket, h.approval, 230)
        self.assertEqual(len(h.io.sends), 1)

    def test_ssm_wrong_instance_or_document_rejected(self):
        h = self.h; h.controller.dispatch(h.ticket, h.approval, 200); h.controller.inspect(h.ticket, 210)
        h.controller.dispatch(h.ticket, h.approval, 230); h.controller.inspect(h.ticket, 240)
        h.controller.dispatch(h.ticket, h.approval, 260)
        result = h.io.get_ssm(h.io.command_id); result['InstanceId'] = 'another-instance'
        with patch.object(h.io, 'get_ssm', return_value=result):
            with self.assertRaises(release_plan.Stop): h.controller.inspect(h.ticket, 270)
        self.assertEqual(len(h.io.sends), 3)

    def test_host_verifies_global_batch_and_service_ticket_together(self):
        h = self.h
        for now in (200, 230):
            h.controller.dispatch(h.ticket, h.approval, now); h.controller.inspect(h.ticket, now + 10)
        h.controller.dispatch(h.ticket, h.approval, 260)
        remote, _ = h.store.read(); ctx = h.io.aws_context
        bundle = {'batchTicket': h.ticket, 'operationId': 'api', 'servicePlan': ctx['plan'],
                  'baseline': ctx['baseline'], 'safety': ctx['safety'], 'documentSha256': ctx['documentSha256']}
        proof = host_authority.verify(bundle, remote, 260, 261)
        self.assertTrue(proof['sameSharedLockVerified']); self.assertFalse(proof['hostExecutionEnabled'])
        for field, value in [('batchTicket', 'f' * 64), ('operationId', 'other'), ('documentSha256', 'f' * 64)]:
            with self.assertRaises(Stop): host_authority.verify(dict(bundle, **{field: value}), remote, 260, 261)
        changed = copy.deepcopy(remote); changed['active']['phase'] = 'frontend-prepared'
        with self.assertRaises(Stop): host_authority.verify(bundle, changed, 260, 261)
        with self.assertRaises(Stop): host_authority.verify(bundle, remote, 200, 261)

    def test_resume_evidence_missing_keeps_lock(self):
        h = self.h; h.run_operations()
        r = h.evidence.get(h.final_key()); r['facts']['resumeVerified'] = False
        with self.assertRaises(Stop): h.controller.complete(h.ticket, h.evidence.put(r), 290)
        state, _ = h.store.read(); self.assertIsNotNone(state['active'])

    def test_software_recovery_reverses_order_without_database_restore(self):
        h = self.h; h.run_operations(); state, _ = h.store.read(); active = state['active']
        active.update(phase='services-recovery-required', index=2)
        observed = {'mcp': h.ops[0]['candidate'], 'api': h.ops[2]['candidate']}
        proof = {'schemaUnchanged': True, 'previousCompatible': True, 'previousRestoreVerified': True,
                 'newWritesPreserved': True, 'externalOutcomesKnown': True, 'reportSha256': 'd' * 64}
        approval = {'ticket': h.ticket, 'actor': 'jessicaKY', 'softwareRollbackAllowed': True}
        plan = rollback_candidate(active, observed, proof, approval)
        self.assertEqual([x['service'] for x in plan['operations']], ['api', 'mcp'])
        self.assertFalse(plan['databaseRestore']); self.assertFalse(plan['automaticExecutionEnabled'])
        for key in ('schemaUnchanged', 'previousCompatible', 'previousRestoreVerified', 'newWritesPreserved', 'externalOutcomesKnown'):
            with self.assertRaises(Stop): rollback_candidate(active, observed, dict(proof, **{key: False}), approval)
        with self.assertRaises(Stop): rollback_candidate(active, dict(observed, api={'imageId': 'unknown'}), proof, approval)
        with self.assertRaises(Stop): rollback_candidate(active, observed, proof, dict(approval, softwareRollbackAllowed=False))


if __name__ == '__main__': unittest.main()
