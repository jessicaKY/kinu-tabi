import copy
import unittest
from unittest.mock import patch
from common import Stop, digest
import mcp_plan as mcp
import aws_gates as aws
from drill import Drill, MemoryStore


def mcp_fixture():
    old = mcp.SERVICE_ID + '-old'
    snapshot = {'name': mcp.SERVICE, 'etag': 'etag-before', 'generation': '1', 'observedGeneration': '1',
                'reconciling': False, 'terminalCondition': {'state': 'CONDITION_SUCCEEDED'},
                'latestReadyRevision': mcp.SERVICE + '/revisions/' + old,
                'latestCreatedRevision': mcp.SERVICE + '/revisions/' + old,
                'ingress': 'INGRESS_TRAFFIC_ALL', 'scaling': {'maxInstanceCount': 2},
                'template': {'revision': old, 'serviceAccount': mcp.RUNTIME, 'timeout': '60s',
                             'containers': [{'image': mcp.IMAGE_PREFIX + 'a' * 64,
                                             'env': [{'name': 'EXAMPLE', 'value': 'synthetic'}],
                                             'resources': {'limits': {'memory': '256Mi'}}}]},
                'traffic': [mcp.target(old, 100)], 'trafficStatuses': [mcp.target(old, 100)]}
    plan = {'version': 1, 'sourceCommit': 'c' * 40, 'image': mcp.IMAGE_PREFIX + 'b' * 64,
            'baselineSha256': digest(snapshot), 'createdAt': 100, 'expiresAt': 1000,
            **{k: 'd' * 64 for k in ('ciEvidence', 'archiveEvidence', 'restoreEvidence',
                                    'compatibilityEvidence', 'quotaEvidence')}}
    compiled = mcp.compile_candidate(plan, snapshot, 150)
    staged = copy.deepcopy(snapshot)
    staged.update(etag='etag-after', generation='2', observedGeneration='2',
                  template=copy.deepcopy(compiled['stageRequest']['body']['template']),
                  traffic=copy.deepcopy(compiled['stagedTraffic']),
                  trafficStatuses=copy.deepcopy(compiled['stagedTraffic']),
                  latestReadyRevision=mcp.SERVICE + '/revisions/' + compiled['candidateRevision'],
                  latestCreatedRevision=mcp.SERVICE + '/revisions/' + compiled['candidateRevision'])
    probe = {'ticket': compiled['ticket'], 'revision': compiled['candidateRevision'],
             'image': compiled['candidateImage'], 'checkedAt': 200, 'passed': True,
             'reportSha256': 'e' * 64, 'sideEffectsDisabled': True}
    return plan, snapshot, compiled, staged, probe


class MCPTests(unittest.TestCase):
    def test_real_protojson_omits_false_and_zero(self):
        plan, before, _, _, _ = mcp_fixture()
        before.pop('reconciling')
        plan['baselineSha256'] = digest(before)
        mcp.compile_candidate(plan, before, 150)
        _, _, compiled, staged, probe = mcp_fixture()
        staged.pop('reconciling')
        for field in ('traffic', 'trafficStatuses'):
            staged[field][1].pop('percent')
            staged[field].reverse()
        staged['lastModifier'] = 'publisher@example.invalid'
        staged['urls'] = ['https://candidate.example.invalid']
        self.assertEqual(mcp.promote_preview(compiled, staged, probe, 210)['query']['updateMask'], 'traffic')
        staged['trafficStatuses'][0]['percent'] = 1
        with self.assertRaises(Stop): mcp.promote_preview(compiled, staged, probe, 210)

    def test_protojson_does_not_hide_config_changes_or_null_reconciling(self):
        for field, value in [('reconciling', None), ('sshEnabled', True), ('invokerIamDisabled', True)]:
            _, _, compiled, staged, probe = mcp_fixture()
            staged[field] = value
            with self.assertRaises(Stop): mcp.promote_preview(compiled, staged, probe, 210)

    def test_stage_preserves_runtime_and_pins_old_traffic(self):
        plan, before, c, _, _ = mcp_fixture()
        request = c['stageRequest']; new = request['body']
        self.assertEqual(new['traffic'][0], mcp.target(c['previousRevision'], 100))
        self.assertEqual(new['traffic'][1]['percent'], 0)
        self.assertEqual(new['template']['containers'][0]['env'], before['template']['containers'][0]['env'])
        self.assertEqual(new['etag'], before['etag'])
        self.assertFalse(request['query']['allowMissing'])
        self.assertFalse(request['query']['forceNewRevision'])
        self.assertEqual(before['template']['containers'][0]['image'], mcp.IMAGE_PREFIX + 'a' * 64)
        self.assertEqual(plan['baselineSha256'], digest(before))

    def test_mutable_wrong_registry_and_same_image_rejected(self):
        for image in ('transport:latest', mcp.IMAGE_PREFIX.replace('transport', 'other') + 'b' * 64,
                      mcp.IMAGE_PREFIX + 'a' * 64):
            plan, before, *_ = mcp_fixture(); plan['image'] = image
            with self.assertRaises(Stop): mcp.compile_candidate(plan, before, 150)

    def test_baseline_tamper_expiry_and_missing_evidence(self):
        for key, value in [('baselineSha256', '0' * 64), ('expiresAt', 120),
                           ('restoreEvidence', ''), ('sourceCommit', 'main')]:
            plan, before, *_ = mcp_fixture(); plan[key] = value
            with self.assertRaises(Stop): mcp.compile_candidate(plan, before, 150)

    def test_dynamic_latest_and_multirevision_baseline_refused(self):
        for traffic in ([{'type': 'TRAFFIC_TARGET_ALLOCATION_TYPE_LATEST', 'percent': 100}],
                        [mcp.target(mcp.SERVICE_ID + '-old', 90), mcp.target(mcp.SERVICE_ID + '-other', 10)]):
            plan, before, *_ = mcp_fixture(); before['traffic'] = traffic
            plan['baselineSha256'] = digest(before)
            with self.assertRaises(Stop): mcp.compile_candidate(plan, before, 150)

    def test_candidate_not_ready_or_failed_never_promotes(self):
        for key, value in [('reconciling', True), ('observedGeneration', '1'),
                           ('terminalCondition', {'state': 'CONDITION_FAILED'})]:
            _, _, c, staged, probe = mcp_fixture(); staged[key] = value
            with self.assertRaises(Stop): mcp.promote_preview(c, staged, probe, 210)

    def test_wrong_candidate_and_traffic_refused(self):
        for change in ('image', 'revision', 'traffic'):
            _, _, c, staged, probe = mcp_fixture()
            if change == 'image': staged['template']['containers'][0]['image'] = mcp.IMAGE_PREFIX + 'f' * 64
            if change == 'revision': staged['latestReadyRevision'] = 'wrong'
            if change == 'traffic': staged['trafficStatuses'] = c['promotedTraffic']
            with self.assertRaises(Stop): mcp.promote_preview(c, staged, probe, 210)

    def test_unapproved_config_drift_refused(self):
        for field in ('serviceAccount', 'timeout', 'newConfigField'):
            _, _, c, staged, probe = mcp_fixture(); staged['template'][field] = 'changed'
            with self.assertRaises(Stop): mcp.promote_preview(c, staged, probe, 210)
        _, _, c, staged, probe = mcp_fixture(); staged['scaling']['maxInstanceCount'] = 10
        with self.assertRaises(Stop): mcp.promote_preview(c, staged, probe, 210)

    def test_probe_must_match_and_have_no_writes(self):
        for key, value in [('ticket', 'f' * 64), ('revision', 'other'), ('image', 'other'),
                           ('checkedAt', -100), ('passed', False), ('sideEffectsDisabled', False)]:
            _, _, c, staged, probe = mcp_fixture(); probe[key] = value
            with self.assertRaises(Stop): mcp.promote_preview(c, staged, probe, 210)

    def test_promotion_changes_only_traffic_and_checks_observed_result(self):
        _, _, c, staged, probe = mcp_fixture()
        request = mcp.promote_preview(c, staged, probe, 210)
        self.assertEqual(set(request['body']), {'name', 'etag', 'traffic'})
        self.assertEqual(request['body']['etag'], 'etag-after')
        with self.assertRaises(Stop): mcp.verify_promoted(c, staged)
        staged['traffic'] = staged['trafficStatuses'] = c['promotedTraffic']
        self.assertFalse(mcp.verify_promoted(c, staged)['businessAcceptanceComplete'])


def aws_fixture(service='try-on-worker'):
    base = {'services': {service: {'imageId': 'sha256:' + 'a' * 64, 'composeFiles': ['/opt/kinu/compose.yaml']}},
            'configFiles': {'/opt/kinu/compose.yaml': 'c' * 64}}
    item = {'imageId': 'sha256:' + 'b' * 64, 'archiveSha256': 'd' * 64, 'sourceCommit': 'e' * 40,
            'sourceMapSha256': 'f' * 64, 'architecture': 'arm64', 'offHostVerified': True,
            'sensitiveLayerReviewPassed': True, 'restoreLoadVerified': True}
    plan = {'version': 1, 'service': service, 'instance': aws.release_plan.INSTANCE,
            'region': aws.release_plan.REGION, 'createdAt': 100, 'expiresAt': 1000,
            'baselineSha256': aws.release_plan.digest(base), 'candidate': item,
            'previous': dict(item, imageId='sha256:' + 'a' * 64),
            'ci': {'sourceCommit': 'e' * 40, 'runId': 1, 'attempt': 1,
                   'conclusion': 'success', 'evidenceSha256': 'a' * 64},
            'schema': aws.release_plan.SCHEMA, 'changesDatabase': False, 'changesConfig': False,
            'approval': {'actor': 'jessicaKY', 'deploymentAllowed': True, 'rollbackAllowed': False},
            'coordination': 'jessicaKY/kinu-tabi:cd/state:release-state/frontend.json'}
    identity = {'ticket': aws.release_plan.digest(plan), 'service': service,
                'imageId': plan['previous']['imageId'], 'checkedAt': 190}
    safety = dict(identity, schema=aws.release_plan.SCHEMA, compatibilityEvidence='a' * 64,
                  backupEvidence='b' * 64, maintenanceApproved=True,
                  quiescence=dict(identity, producerFenceEvidence='c' * 64, activeWork=0,
                                  uncertainWork=0, noNewClaims=True, fenceHeldUntilAcceptance=True,
                                  resumeRequiresAcceptance=True))
    return plan, base, safety


class AWSGateTests(unittest.TestCase):
    def test_all_five_services_remain_preparation_only(self):
        for service in aws.release_plan.ROLES:
            p, b, s = aws_fixture(service); c = aws.compile_guarded(p, b, s, 200)
            self.assertFalse(c['mayExecute']); self.assertFalse(c['automaticRollback'])
            self.assertEqual(c['releaseCommand'][-1], service)

    def test_work_in_progress_uncertain_or_boolean_count_blocks(self):
        for field, value in [('activeWork', 1), ('uncertainWork', 1), ('activeWork', False)]:
            p, b, s = aws_fixture(); s['quiescence'][field] = value
            with self.assertRaises(Stop): aws.compile_guarded(p, b, s, 200)

    def test_idle_alone_not_enough_without_fence(self):
        for field, value in [('noNewClaims', False), ('producerFenceEvidence', ''),
                             ('fenceHeldUntilAcceptance', False), ('resumeRequiresAcceptance', False)]:
            p, b, s = aws_fixture(); s['quiescence'][field] = value
            with self.assertRaises(Stop): aws.compile_guarded(p, b, s, 200)

    def test_stale_foreign_or_future_drain_rejected(self):
        for field, value in [('checkedAt', 100), ('checkedAt', 201), ('service', 'api'),
                             ('imageId', 'other'), ('ticket', '0' * 64)]:
            p, b, s = aws_fixture(); s['quiescence'][field] = value
            with self.assertRaises(Stop): aws.compile_guarded(p, b, s, 200)

    def test_maintenance_schema_backup_and_compatibility_required(self):
        for field, value in [('maintenanceApproved', False), ('schema', 'other'),
                             ('backupEvidence', ''), ('compatibilityEvidence', '')]:
            p, b, s = aws_fixture(); s[field] = value
            with self.assertRaises(Stop): aws.compile_guarded(p, b, s, 200)


class DrillTests(unittest.TestCase):
    def setUp(self):
        self.published = {'sourceCommit': 'f' * 40, 'recoveryRequired': False}
        self.store = MemoryStore({'authority': 'github', 'enabled': True, 'macPublisherEnabled': False,
                                  'published': self.published, 'active': None})
        self.d = Drill(self.store)
        self.requests = [{'stage': 'synthetic'}, {'promote': 'synthetic'}, {'replace': 'synthetic'}]
        self.plan = {'version': 1, 'baselineSha256': digest(self.published), 'sourceCommit': 'a' * 40,
                     'createdAt': 100, 'expiresAt': 1000, 'operations': [
                         {'id': str(i), 'service': service, 'kind': kind, 'requestSha256': digest(self.requests[i])}
                         for i, (service, kind) in enumerate([('mcp', 'stage'), ('mcp', 'promote'), ('api', 'replace')])]}
        self.ticket = self.d.prepare(self.plan, 150)
        self.approval = {'ticket': self.ticket, 'actor': 'jessicaKY', 'expiresAt': 900, 'confirmed': True}
        self.sends = []

    def send(self, request):
        self.sends.append(request)
        return 'fake-operation-' + str(len(self.sends))

    def request(self):
        index = self.store.state['active']['index']
        self.d.request_once(self.ticket, self.approval, self.requests[index], 200, self.send)

    def proof(self, passed=True):
        a = self.store.state['active']; op = a['operation']
        return {'ticket': self.ticket, 'operationId': op['id'], 'resultId': a['resultId'],
                'requestSha256': op['requestSha256'], 'checkedAt': 210,
                'passed': passed, 'reportSha256': 'e' * 64}

    def finish_operations(self):
        for _ in range(3):
            self.request(); a = self.store.state['active']
            self.d.observe(self.ticket, a['resultId'], 'success')
            self.d.accept(self.ticket, self.proof(), 220)

    def acceptance(self):
        origins = ('https://www.jessicakylin.com', 'https://kinu-tabi.vercel.app',
                   'https://43.213.13.28', 'http://127.0.0.1:5173')
        return {'ticket': self.ticket, 'checkedAt': 230,
                **{k: 'a' * 64 for k in ('sourceArchive', 'artifactArchive', 'compatibilityEvidence',
                                        'unchangedBusinessEvidence', 'resumeEvidence')},
                'entries': {origin: {'passed': True, 'testedThisRun': origin != origins[-1],
                                     'reportSha256': 'b' * 64} for origin in origins}}

    def test_no_cloud_store_allowed(self):
        with self.assertRaises(Stop): Drill(object())

    def test_frontend_lock_and_recovery_prevent_service_prepare(self):
        for active, recovery in [({'phase': 'frontend-prepared'}, False), (None, True)]:
            state = copy.deepcopy(self.store.state); state['active'] = active
            state['published']['recoveryRequired'] = recovery
            with self.assertRaises(Stop): Drill(MemoryStore(state)).prepare(self.plan, 150)

    def test_wrong_order_and_duplicate_operation_refused(self):
        for ops in ([self.plan['operations'][1], self.plan['operations'][0]],
                    [self.plan['operations'][2], self.plan['operations'][2]], [self.plan['operations'][0]]):
            plan = copy.deepcopy(self.plan); plan['operations'] = ops
            from drill import validate_plan
            with self.assertRaises(Stop): validate_plan(plan)

    def test_approval_scope_actor_expiry_and_request_tamper(self):
        for field, value in [('ticket', '0' * 64), ('actor', 'someone'), ('confirmed', False), ('expiresAt', 190)]:
            approval = dict(self.approval, **{field: value})
            with self.assertRaises(Stop): self.d.request_once(self.ticket, approval, self.requests[0], 200, self.send)
        with self.assertRaises(Stop): self.d.request_once(self.ticket, self.approval, {'changed': True}, 200, self.send)
        self.assertEqual(self.sends, [])

    def test_cas_conflict_prevents_send(self):
        with patch.object(self.store, 'write', side_effect=Stop('conflict')):
            with self.assertRaises(Stop): self.request()
        self.assertEqual(self.sends, [])

    def test_lost_response_keeps_intent_and_never_resends(self):
        def timeout(req): self.send(req); raise TimeoutError()
        with self.assertRaises(TimeoutError):
            self.d.request_once(self.ticket, self.approval, self.requests[0], 200, timeout)
        with self.assertRaises(Stop): self.request()
        self.assertEqual(len(self.sends), 1)
        self.assertEqual(self.store.state['active']['phase'], 'offline-operation-requested')

    def test_result_record_write_failure_never_resends(self):
        original = self.store.write
        count = 0
        def write(*args):
            nonlocal count
            count += 1
            if count == 2: raise OSError('simulated persistence failure')
            return original(*args)
        with patch.object(self.store, 'write', side_effect=write):
            with self.assertRaises(OSError): self.request()
        with self.assertRaises(Stop): self.request()
        self.assertEqual(len(self.sends), 1)

    def test_pending_and_wrong_result_cannot_advance(self):
        self.request(); result_id = self.store.state['active']['resultId']
        self.d.observe(self.ticket, result_id, 'pending')
        with self.assertRaises(Stop): self.d.observe(self.ticket, 'other', 'success')
        with self.assertRaises(Stop): self.d.accept(self.ticket, self.proof(), 220)
        with self.assertRaises(Stop): self.request()

    def test_operation_failure_retains_lock(self):
        self.request(); self.d.observe(self.ticket, self.store.state['active']['resultId'], 'failed')
        self.assertTrue(self.store.state['published']['recoveryRequired'])
        with self.assertRaises(Stop): self.request()
        self.assertEqual(len(self.sends), 1)

    def test_acceptance_failure_stops_remaining_services(self):
        self.request(); self.d.observe(self.ticket, self.store.state['active']['resultId'], 'success')
        self.d.accept(self.ticket, self.proof(False), 220)
        self.assertTrue(self.store.state['published']['recoveryRequired'])
        with self.assertRaises(Stop): self.request()
        self.assertEqual(len(self.sends), 1)

    def test_old_or_foreign_evidence_refused(self):
        self.request(); self.d.observe(self.ticket, self.store.state['active']['resultId'], 'success')
        for field, value in [('checkedAt', 190), ('requestSha256', '0' * 64), ('resultId', 'other'), ('operationId', 'other')]:
            with self.assertRaises(Stop): self.d.accept(self.ticket, dict(self.proof(), **{field: value}), 220)
        self.assertEqual(self.store.state['active']['index'], 0)

    def test_plan_drift_and_published_drift_stop_dispatch(self):
        self.store.state['active']['plan']['sourceCommit'] = 'b' * 40
        with self.assertRaises(Stop): self.request()
        self.store.state['active']['plan'] = copy.deepcopy(self.plan)
        self.store.state['published']['sourceCommit'] = 'c' * 40
        with self.assertRaises(Stop): self.request()
        self.assertEqual(self.sends, [])

    def test_no_premature_complete_and_archive_failure_holds_lock(self):
        with self.assertRaises(Stop): self.d.complete(self.ticket, self.acceptance(), 240)
        self.finish_operations()
        with patch.object(self.store, 'write', side_effect=OSError('archive failed')):
            with self.assertRaises(OSError): self.d.complete(self.ticket, self.acceptance(), 240)
        self.assertIsNotNone(self.store.state['active']); self.assertEqual(self.store.records, [])

    def test_missing_entry_wrong_inheritance_and_no_resume_proof_block(self):
        self.finish_operations()
        for change in ('missing', 'inherit', 'resume'):
            acceptance = self.acceptance()
            if change == 'missing': acceptance['entries'].pop('https://43.213.13.28')
            if change == 'inherit': acceptance['entries']['https://43.213.13.28']['testedThisRun'] = False
            if change == 'resume': acceptance['resumeEvidence'] = ''
            with self.assertRaises(Stop): self.d.complete(self.ticket, acceptance, 240)
        self.assertIsNotNone(self.store.state['active'])

    def test_complete_records_simulation_without_overwriting_frontend(self):
        self.finish_operations(); record = self.d.complete(self.ticket, self.acceptance(), 240)
        self.assertEqual(len(self.sends), 3); self.assertEqual(len(self.store.records), 1)
        self.assertIsNone(self.store.state['active'])
        self.assertEqual(self.store.state['published'], self.published)
        self.assertEqual(record['mode'], 'offline-drill-not-production')


if __name__ == '__main__':
    unittest.main()
