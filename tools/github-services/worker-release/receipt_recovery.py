"""One reviewed, read-only completion of the already successful admin worker update.

No deployment, retry, fence mutation or rollback is available in this module.
Historical receipts keep their observation times; a fresh AWS audit supplies the
current service evidence before the existing controller completes the same ticket.
"""
import copy
import hashlib
import json
import re
import subprocess
from pathlib import Path
from common import need, digest, fresh, sha
from evidence_store import receipt
from service_controller import Controller, PREFLIGHT
from shared_store import PREFIX
import update_plan

TICKET = 'cde159b4c7ac1d986650315f997d630387b56604999c1d40442467ad3791cba8'
COMMAND = '8a267335-f594-472f-b87d-20daa601871a'
SOURCE = 'a81f0920c6c9cc3bc42c53e9eb68039e627f9f3e'
HOST_TICKET = '80dfa4b1cb7d905b022ce794b65b12311d9c725c0718bc1c8845e987e82b4332'
ORIGINAL_COLLECTOR = '4c983949c69151c003149e4b7bab8c30b3f7c38f854a986988bf90a4388a5fde'
INSTANCE = 'i-0822339ee16c1a738'
REGION = 'ap-east-2'
APPROVAL = '可以，交由本串修復並接續上線'


def authorization(state, source, now):
    r = state.get('adminWorkerReceiptRecovery') or {}
    a = state.get('active') or {}
    need(r.get('controllerSource') == source and sha(source, 40) and source != SOURCE and
         r.get('ticket') == TICKET and r.get('resultId') == COMMAND and
         r.get('approval') == APPROVAL and r.get('mode') == 'read-only-completion' and
         r.get('status') in ('prepared', 'accepting') and
         type(r.get('expiresAt')) is int and now < r['expiresAt'] <= r['createdAt'] + 3600,
         'Missing reviewed same-ticket recovery')
    fresh(r['createdAt'], now, 3600)
    need(a.get('ticket') == TICKET and digest(a['plan']) == TICKET and
         a['plan']['sourceCommit'] == SOURCE and a.get('resultId') == COMMAND and
         a.get('phase') in ('services-sent', 'services-awaiting-completion') and
         a['publishedBefore'] == state['published'] and not state['published'].get('recoveryRequired') and
         digest(state['published']) == r.get('publishedSha256') and
         digest(a['hostContext']) == HOST_TICKET and
         a['plan']['operations'] == [update_plan.operation(a['hostContext']['updatePlan'], a['plan']['createdAt'])],
         'Original worker transaction changed')
    need(re.fullmatch(r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}', r.get('auditCommandId', '')) and
         r['auditCommandId'] != COMMAND and sha(r.get('auditSha256')) and
         r.get('auditProgramSha256') == hashlib.sha256(Path(__file__).with_name('receipt_recovery_audit.py').read_bytes()).hexdigest(),
         'Unpinned current host audit')
    return r


def get_audit(credentials, command_id):
    """Only GetCommandInvocation for the pinned read-only diagnostic command."""
    from aws_transport import memory_json_handle
    body = {'CommandId': command_id, 'InstanceId': INSTANCE, 'PluginName': 'aws:runShellScript'}
    env = {'PATH': '/usr/local/bin:/usr/bin:/bin', 'HOME': '/nonexistent', 'LANG': 'C.UTF-8',
           'AWS_CONFIG_FILE': '/dev/null', 'AWS_SHARED_CREDENTIALS_FILE': '/dev/null',
           'AWS_EC2_METADATA_DISABLED': 'true', 'AWS_MAX_ATTEMPTS': '1', 'AWS_PAGER': '',
           'AWS_ACCESS_KEY_ID': credentials['AccessKeyId'], 'AWS_SECRET_ACCESS_KEY': credentials['SecretAccessKey'],
           'AWS_SESSION_TOKEN': credentials['SessionToken']}
    with memory_json_handle(body) as fd:
        p = subprocess.run(['aws', 'ssm', 'get-command-invocation', '--region', REGION,
                            '--cli-input-json', 'file:///proc/self/fd/' + str(fd), '--output', 'json', '--no-cli-pager',
                            '--cli-connect-timeout', '10', '--cli-read-timeout', '20'],
                           pass_fds=(fd,), capture_output=True, text=True, timeout=45, env=env)
    need(p.returncode == 0 and len(p.stdout) <= 24000, 'Current audit unavailable')
    return json.loads(p.stdout)


def verify_receipts(original, audit_invocation, active, recovery, now):
    import ssm_contract
    need(ssm_contract.invocation_status(original, COMMAND)['status'] == 'success' and
         original.get('DocumentVersion') == '2' and not original.get('StandardErrorContent'),
         'Original command not successful')
    result = json.loads(original['StandardOutputContent'])
    expected = dict(update_plan.expected(active['hostContext']['updatePlan']),
                    requestTicket=HOST_TICKET, batchTicket=TICKET)
    need(set(result) == set(expected) | {'checkedAt'} and all(result[k] == v for k, v in expected.items()) and
         active['requestedAt'] <= result['checkedAt'] <= active['plan']['expiresAt'], 'Original receipt changed')
    v = audit_invocation
    need(v['CommandId'] == recovery['auditCommandId'] and v['InstanceId'] == INSTANCE and
         v['DocumentName'] == 'AWS-RunShellScript' and v['PluginName'] == 'aws:runShellScript' and
         v['Status'] == 'Success' and v['ResponseCode'] == 0 and not v.get('StandardErrorContent'),
         'Pinned audit command failed or changed')
    audit = json.loads(v['StandardOutputContent'])
    need(digest(audit) == recovery['auditSha256'] and audit['ticket'] == TICKET and
         audit['requestTicket'] == HOST_TICKET and audit['originalResultSha256'] == digest(result) and
         audit['images'] == expected['images'] and audit['configurationSha256'] == expected['configurationSha256'] and
         audit['auditProgramSha256'] == recovery['auditProgramSha256'] and
         all(audit[k] is True for k in ('apiHealthy', 'otherServicesUnchanged', 'resumeVerified',
                                      'sourcesVerified', 'configurationVerified', 'journalVerified')),
         'Current audit does not verify the same completed update')
    fresh(audit['checkedAt'], now, 300)
    need(audit['checkedAt'] >= result['checkedAt'] and sha(audit['journalSha256']), 'Audit predates original completion')
    return audit


class CompletionController(Controller):
    def preflight(self, plan, now):
        # Validate the old dispatch proofs at the actual dispatch time. This is
        # historical authorization, not a refreshed quota observation or deploy.
        need(digest(plan) == TICKET, 'Recovery only accepts the original plan')
        super().preflight(plan, self.original_requested_at)
        fresh(self.current_quota['checkedAt'], now, 3600)
        need(self.current_quota['computeUsedUSD'] < 9.5 and self.current_quota['computeLimitUSD'] == 12 and
             self.current_quota['noPaidOverage'] is True, 'Current recovery quota invalid')


def run(env, run, api, store, evidence, config, policy, clock, *, read_audit=get_audit, final_collect=None):
    from aws_transport import AwsServiceIO
    import service_identity, preflight_collectors, live_acceptance
    now = int(clock()); state, rev = store.read()
    need(env['INPUT_ACTION'] == '查核既有批次' and env['INPUT_TICKET'] == TICKET, 'Recovery cannot deploy')
    r = authorization(state, run['sourceCommit'], now); a = state['active']
    preflight_collectors.collect_ci(api, run['sourceCommit'], r['ciRun'], policy)
    need(api('GET', PREFIX + 'git/ref/heads/main', None)['object']['sha'] == run['sourceCommit'], 'Recovery main changed')
    identities = service_identity.Identities(env, store, clock=clock)
    original = AwsServiceIO(identities.aws, store, clock=clock).get_ssm(COMMAND)
    audit = verify_receipts(original, read_audit(identities.aws(), r['auditCommandId']), a, r, int(clock()))
    collector = digest({p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in
                        (Path(__file__), Path(__file__).with_name('receipt_recovery_audit.py'),
                         Path(__file__).parents[1] / 'offline-release/remote_evidence.py')})
    trusted = dict.fromkeys(PREFLIGHT, ORIGINAL_COLLECTOR); trusted.update(operation=collector, final=collector)
    controller = CompletionController(store, evidence, None, trusted)
    controller.original_requested_at = a['requestedAt']; controller.current_quota = run['quota']
    controller.preflight(a['plan'], int(clock()))
    op = a['operation']
    key = evidence.put(receipt('operation', digest(op), SOURCE, audit['checkedAt'], collector,
                               {'ticket': TICKET, 'resultId': COMMAND, 'identity': op['candidate'],
                                'configurationSha256': op['configurationSha256'], 'passed': True}))
    current, rev = store.read(); need(current == state, 'Recovery state moved during readback')
    if a['phase'] == 'services-sent':
        need(a['index'] == 0 and a['results'] == [], 'Original operation advanced unexpectedly')
        a.update(index=1, results=[{'operationId': op['id'], 'evidence': key, 'checkedAt': audit['checkedAt']}],
                 phase='services-awaiting-completion')
    else:
        need(a['index'] == 1 and len(a['results']) == 1 and a['results'][0]['evidence'] == key,
             'Completion recovery proof changed')
    r.update(status='accepting', originalReceiptCheckedAt=json.loads(original['StandardOutputContent'])['checkedAt'],
             auditCheckedAt=audit['checkedAt'], operationEvidence=key, recoveryRun=run['id'], commandsSent=0)
    store.write(rev, state, 'Record fresh read-only acceptance of original successful worker command')
    final_key, report = (final_collect or live_acceptance.collect)(store, evidence, controller, TICKET, config, env, clock)
    revision = controller.complete(TICKET, final_key, int(clock()))
    return {'completed': True, 'ticket': TICKET, 'originalCommand': COMMAND, 'commandsSent': 0,
            'stateCommit': revision, 'finalEvidence': final_key, 'verificationVersion': 2, 'entries': report['entries']}
