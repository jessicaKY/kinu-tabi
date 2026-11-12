"""Step 7 preconditions wrapping the existing offline AWS compiler.

No runtime/worker behavior is changed. An idle count without a durable intake fence
does not permit replacement. Evidence resolution/authenticity needs a live adapter.
"""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'aws-preparation'))
import release_plan
from common import need, fresh, evidence, exact


def compile_guarded(plan, baseline, safety, now):
    compiled = release_plan.compile_plan(plan, baseline, now)
    exact(safety, 'ticket service imageId checkedAt schema compatibilityEvidence backupEvidence '
                  'maintenanceApproved quiescence')
    need(safety['ticket'] == compiled['ticket'] and safety['service'] == compiled['service'] and
         safety['imageId'] == compiled['expectedImage'] and safety['schema'] == release_plan.SCHEMA,
         '安全檢查不屬於本次服務／版本')
    fresh(safety['checkedAt'], now, 60)
    evidence(safety['compatibilityEvidence'])
    evidence(safety['backupEvidence'])
    # Current single-host topology cannot promise uninterrupted replacement.
    need(safety['maintenanceApproved'] is True, '單機更新需要已確認的維護窗口')
    q = safety['quiescence']
    exact(q, 'ticket service imageId checkedAt producerFenceEvidence activeWork uncertainWork '
             'noNewClaims fenceHeldUntilAcceptance resumeRequiresAcceptance')
    need(q['ticket'] == compiled['ticket'] and q['service'] == compiled['service'] and
         q['imageId'] == compiled['expectedImage'], '排空證據版本不符')
    fresh(q['checkedAt'], now, 60)
    evidence(q['producerFenceEvidence'])
    need(type(q['activeWork']) is int and q['activeWork'] == 0 and
         type(q['uncertainWork']) is int and q['uncertainWork'] == 0 and
         q['noNewClaims'] is True and q['fenceHeldUntilAcceptance'] is True and
         q['resumeRequiresAcceptance'] is True, '尚未阻止新工作、排空或釐清未知結果')
    compiled['safety'] = safety
    compiled['mode'] = 'offline-preparation'
    compiled['mayExecute'] = False
    compiled['knownMissingRuntimeCapability'] = 'trusted intake fence and drain collector not installed'
    return compiled
