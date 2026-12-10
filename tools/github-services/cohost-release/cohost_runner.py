"""One cohost ticket through the existing manual services-cd workflow.

Host dispatch occurs at most once. Later inspection can record the approved
management/owner final receipt, but never repeats the host migration. The runner
does not promote secrets or manufacture owner restoration/website evidence.
"""
import copy
import hashlib
import json
from pathlib import Path
import time
from common import need, digest, exact, sha
from service_controller import Controller
from cohost_driver import CohostDriver
from aws_transport import AwsServiceIO
from shared_store import PREFIX
import cohost_plan
import cohost_request
import preflight_collectors as collectors
import service_identity
import ssm_contract

HERE = Path(__file__).resolve().parent
FINAL_PHASE = 'awaiting-cohost-final'
FINAL_PHASES = ('services-awaiting-completion', FINAL_PHASE)


def collector_hashes(config):
    files = sorted(HERE.glob('*.py'))
    code = digest({p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files})
    result = {k: code for k in ('ci', 'quota', 'archives', 'compatibility', 'operation')}
    need(sha(config['finalCollectorSha256']), 'Reviewed management final collector must be pinned')
    result['final'] = config['finalCollectorSha256']
    return result


def validate_config(config):
    exact(config, 'releaseType frontendSource cohostPlan hostRuntime archives finalCollectorSha256')
    need(config['releaseType'] == 'cohost' and config['frontendSource'] == 'published-before' and
         sha(config['finalCollectorSha256']), 'Wrong fixed cohost release profile')
    exact(config['archives'], 'previous candidate')
    for pins in config['archives'].values():
        need(isinstance(pins, list) and 1 <= len(pins) <= len(cohost_plan.ROLES),
             'Bounded previous/candidate archive pins required')
        for pin in pins:
            exact(pin, 'plan commit path manifestSha256 recordSha256')
            need(isinstance(pin['plan'], str) and pin['plan'] and sha(pin['commit'], 40) and
                 isinstance(pin['path'], str) and pin['path'].startswith('tools/github-services/') and
                 '..' not in pin['path'].split('/') and sha(pin['manifestSha256']) and
                 sha(pin['recordSha256']), 'Archive proof must be a pinned reviewed source manifest')
    exact(config['hostRuntime'], 'plan planSha256 bundleSha256 loaderSha256 runtimeDocument packageSha256')
    runtime = config['hostRuntime']
    need(isinstance(runtime['plan'], str) and runtime['plan'] and all(sha(runtime[k]) for k in
         ('planSha256', 'bundleSha256', 'loaderSha256', 'packageSha256')) and
         runtime['packageSha256'] == config['cohostPlan']['package']['sha256'],
         'Cohost runtime/package fingerprints incomplete')
    need(runtime['runtimeDocument'] == {'name': ssm_contract.DOCUMENT, 'version': '2',
         'sha256': ssm_contract.RUNTIME_DOCUMENT_SHA, 'executionTimeoutSeconds': 900},
         'Cohost must use the existing reviewed fixed SSM document')


def archives(api, state, config):
    manifests = {}
    for side, pins in config['archives'].items():
        rows = []
        for pin in pins:
            matches = [r for r in state.get('serviceImageArchives', [])
                       if r.get('plan') == pin['plan'] and r.get('commit') == pin['commit']]
            need(len(matches) == 1 and digest(matches[0]) == pin['recordSha256'],
                 'Cohost archive preservation receipt missing')
            record = matches[0]
            manifest = collectors.file_json(api, pin['path'], pin['commit'], pin['manifestSha256'])
            need(all(record.get(k) is True and manifest.get(k) is True for k in
                 ('restoreLoadVerified', 'sensitiveLayerReviewPassed')) and
                 record.get('downloadVerified') is True and
                 manifest['archive']['sha256'] == record['sha256'] and
                 manifest['archive']['bytes'] == record['bytes'], 'Cohost archive is not verified/restored')
            rows.append(manifest)
        manifests[side] = rows
    p = config['cohostPlan']
    for role in cohost_plan.ROLES:
        old = p['baseline'][role]
        new = p['target']['services'][role]
        before = [m['services'][role] for m in manifests['previous']
                  if role in m['services'] and m['services'][role]['imageId'] == old['imageId']]
        after = [m['services'][role] for m in manifests['candidate']
                 if role in m['services'] and m['services'][role]['imageId'] == new['imageId']]
        need(len(before) == 1 and len(after) == 1 and
             all(after[0].get(k) == new[k] for k in ('imageId', 'sourceMapSha256', 'markerSha256')),
             'Current/candidate writer image provenance differs')
    return {'candidateSaved': True, 'previousSaved': True,
            'restoreVerified': True, 'sensitiveReviewPassed': True}


def installation(state, config):
    expected = config['hostRuntime']
    proof = state.get('servicePrerequisites', {}).get(expected['plan'], {})
    need(all(proof.get(k) == v for k, v in expected.items()) and
         proof.get('executorEnabled') is True and proof.get('servicesUnchanged') is True and
         proof.get('rdsUnchanged') is True and proof.get('privateKeyExported') is False and
         proof.get('imagesLoaded') is True and
         proof.get('images') == {r: config['cohostPlan']['target']['services'][r]['imageId']
                                for r in cohost_plan.ROLES},
         'Cohost fixed executor/input package/images not installed and verified')


def _pending(ticket, phase, result_id, commands_sent=0):
    return {'completed': False, 'service': 'cohost', 'ticket': ticket, 'phase': phase,
            'resultId': result_id, 'commandsSent': commands_sent,
            'secretPromotionAndOwnerRestoreRequired': True, 'sharedLockRetained': True}


def _finalize(api, store, evidence, controller, aws, p, ticket, config, now, commands_sent=0):
    state, revision = store.read()
    active = state.get('active') or {}
    need(active.get('ticket') == ticket and digest(active['plan']) == ticket and
         active.get('phase') in FINAL_PHASES and active['publishedBefore'] == state['published'] and
         not state['published'].get('recoveryRequired') and len(active['results']) == 1 and
         active['index'] == 1, 'Cohost host operation has not been accepted')
    if active['phase'] != FINAL_PHASE:
        active['phase'] = FINAL_PHASE
        store.write(revision, state, 'Retain cohost ticket pending management promotion and owner acceptance')
        state, _ = store.read()
        active = state['active']
        need(active['ticket'] == ticket and active['phase'] == FINAL_PHASE,
             'Cohost final-wait transition changed')
    pin = state.get('cohostFinalEvidence', {}).get(ticket)
    if pin is None:
        return _pending(ticket, FINAL_PHASE, active['resultId'], commands_sent)
    exact(pin, 'evidenceSha256 collectorSha256')
    need(sha(pin['evidenceSha256']) and pin['collectorSha256'] == config['finalCollectorSha256'],
         'Cohost final evidence is not from the approved management collector')
    op = active['plan']['operations'][0]
    need(op == cohost_plan.operation(p, min(now, p['expiresAt'] - 1)) and
         api('GET', PREFIX + 'git/ref/heads/main', None)['object']['sha'] == p['sourceCommit'],
         'Cohost source or target changed before final recording')
    key = pin['evidenceSha256']
    facts = controller.proof(key, 'final', ticket, p['sourceCommit'], now, active['results'][0]['checkedAt'])
    cohost_plan.validate_final(facts)
    need(facts['ticket'] == ticket and facts['requestTicket'] == digest(active['hostContext']) and
         facts['resultId'] == active['resultId'] and facts['identity'] == op['candidate'] and
         facts['configurationSha256'] == op['configurationSha256'] and
         facts['bindingSha256'] == p['target']['bindingSha256'] and
         facts['appSecretVersionId'] == p['target']['appSecretVersionId'],
         'Cohost final evidence belongs to a different target/ticket')
    # Read only the original provider command; never create a new host request.
    invocation = aws.get_ssm(active['resultId'])
    need(ssm_contract.invocation_status(invocation, active['resultId'])['status'] == 'success',
         'Accepted cohost provider result no longer readable as success')
    raw = invocation.get('StandardOutputContent', '')
    need(isinstance(raw, str) and len(raw) < 20000, 'Invalid original cohost host receipt')
    host = json.loads(raw)
    need(isinstance(host, dict) and host.get('requestTicket') == facts['requestTicket'] and
         host.get('batchTicket') == ticket and type(host.get('checkedAt')) is int and
         p['createdAt'] <= host['checkedAt'] <= active['results'][0]['checkedAt'] and
         digest(host) == facts['hostReceiptSha256'], 'Final receipt differs from original SSM result')
    proof = {k: v for k, v in host.items() if k not in ('requestTicket', 'batchTicket', 'checkedAt')}
    cohost_plan.validate_result(p, proof)
    need(all(facts[k] == proof[k] for k in ('backupCipherSha256', 'backupKey', 'appSecretVersionId')),
         'Owner restore/promotion must reference this exact host backup/version')
    # Controller independently verifies this typed final record before publishing
    # all five images/binding and clearing the existing shared transaction.
    revision = controller.complete(ticket, key, now)
    return {'completed': True, 'service': 'cohost', 'ticket': ticket, 'stateCommit': revision,
            'finalEvidence': key, 'commandsSent': commands_sent,
            'secretPromotionVerified': True, 'ownerRestoreVerified': True, 'websiteAccepted': True,
            'ownerRestoreMode': 'owner-mac-tool-rehearsal', 'websiteVerificationMode': 'tool-verification',
            'humanAcceptanceConfirmed': False}


def run(env, run, api, store, evidence, config, policy, *, clock=time.time, sleep=time.sleep,
        make_aws=None):
    validate_config(config)
    now = int(clock())
    source = run['sourceCommit']
    state, revision = store.read()
    action = env['INPUT_ACTION']
    trusted = collector_hashes(config)
    if action == '準備整套發布':
        need(state.get('authority') == 'github' and state.get('enabled') is True and
             state.get('macPublisherEnabled') is False and state.get('active') is None and
             not state['published'].get('recoveryRequired'), 'Shared publication unavailable')
        ci_id = env.get('INPUT_CI_RUN', '')
        need(ci_id.isdecimal() and int(ci_id) > 0, 'Successful independent CI run required')
        p = copy.deepcopy(config['cohostPlan'])
        p.update(sourceCommit=source, createdAt=now, expiresAt=now + 3600)
        op = cohost_plan.operation(p, now)
        facts = {'ci': collectors.collect_ci(api, source, int(ci_id), policy),
                 'archives': archives(api, state, config),
                 'quota': collectors.collect_quota(run['quota'], json.loads(env.get('INPUT_CAPACITY', '{}')), now),
                 'compatibility': {'schema': cohost_plan.SCHEMA, 'changesDatabase': True,
                                   'backwardCompatible': False, 'order': [cohost_plan.KIND]}}
        installation(state, config)
        plan = {'version': 1, 'sourceCommit': source, 'baselineSha256': digest(state['published']),
                'createdAt': now, 'expiresAt': now + 3600, 'operations': [op], 'evidence': {}}
        reservation = {'phase': 'services-preparing', 'sourceCommit': source,
                       'publishedSha256': plan['baselineSha256'], 'runId': run['id'], 'startedAt': now,
                       'configurationSha256': digest(config)}
        state['active'] = reservation
        store.write(revision, state, 'Reserve shared lock for fixed five-writer database cohost migration')
        plan['evidence'] = collectors.seal(evidence, plan, facts, trusted['ci'], now)
        ticket = Controller(store, evidence, None, trusted).prepare(plan, int(clock()), reservation)
        return {'prepared': True, 'ticket': ticket, 'sourceCommit': source,
                'expiresAt': plan['expiresAt'], 'deployed': False, 'service': 'cohost'}
    need(action in ('執行已核准批次', '查核既有批次'), 'Unsupported cohost action')
    active = state.get('active') or {}
    ticket = env.get('INPUT_TICKET', '')
    need(sha(ticket) and active.get('ticket') == ticket and digest(active['plan']) == ticket and
         active['plan']['sourceCommit'] == source, 'Cohost batch identity changed')
    identities = service_identity.Identities(env, store, clock=clock)
    aws = make_aws(store) if make_aws else AwsServiceIO(identities.aws, store, clock=clock)
    p = copy.deepcopy(config['cohostPlan'])
    p.update(sourceCommit=source, createdAt=active['plan']['createdAt'], expiresAt=active['plan']['expiresAt'])
    # Historical validation is only for inspecting an existing operation/final
    # record. Dispatch below still requires current unexpired authorization.
    checked_time = min(now, p['expiresAt'] - 1)
    op = cohost_plan.operation(p, checked_time)
    need(active['plan']['operations'] == [op], 'Cohost configuration no longer matches this ticket')
    driver = CohostDriver(p, aws, evidence, source, trusted['operation'])
    driver.context = cohost_request.context(op, p, ticket, checked_time)
    controller = Controller(store, evidence, driver, trusted)
    if active['phase'] in FINAL_PHASES:
        return _finalize(api, store, evidence, controller, aws, p, ticket, config, now)
    if action == '查核既有批次' and (now >= p['expiresAt'] or state['published'].get('recoveryRequired')):
        identities.gate()
        result_id = active.get('resultId')
        status = aws.get_ssm(result_id)['Status'] if result_id else 'requires-reviewed-recovery'
        return dict(_pending(ticket, active['phase'], result_id), providerStatus=status,
                    stateChanged=False)
    need(active['publishedBefore'] == state['published'] and
         not state['published'].get('recoveryRequired'), 'Published baseline requires reviewed recovery')
    if action == '查核既有批次':
        phase = controller.inspect(ticket, now) if active['phase'] == 'services-sent' else active['phase']
        if phase in FINAL_PHASES:
            return _finalize(api, store, evidence, controller, aws, p, ticket, config, int(clock()))
        return _pending(ticket, phase, active.get('resultId'))
    need(now < p['expiresAt'], 'Cohost dispatch authorization expired; inspect existing ticket')
    approval = {'ticket': ticket, 'actor': 'jessicaKY', 'confirmed': True, 'expiresAt': p['expiresAt']}
    deadline = min(p['expiresAt'], now + 1200)
    commands_sent = 0
    while int(clock()) < deadline:
        current, _ = store.read()
        current_active = current.get('active') or {}
        need(current_active.get('ticket') == ticket, 'Cohost active ticket changed')
        phase = current_active['phase']
        if phase == 'services-prepared':
            controller.dispatch(ticket, approval, int(clock()))
            commands_sent += 1
        elif phase == 'services-sent':
            outcome = controller.inspect(ticket, int(clock()))
            if outcome == 'pending':
                sleep(10)
            elif outcome == 'failed':
                raise ValueError('Cohost operation failed; retain original ticket and provider ID')
        elif phase in FINAL_PHASES:
            return _finalize(api, store, evidence, controller, aws, p, ticket, config,
                             int(clock()), commands_sent)
        else:
            raise ValueError('Ambiguous cohost operation; inspect without resending')
    raise ValueError('Bounded wait ended; inspect the same cohost command, never dispatch again')
