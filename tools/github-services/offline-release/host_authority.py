"""Host-side verification candidate for the same GitHub active batch.

The caller must obtain a fresh authenticated remote state, not an arbitrary local
snapshot. This pure verifier neither fetches credentials nor runs host commands.
"""
from common import need, digest, sha, fresh
import aws_gates
import ssm_contract


def verify(bundle, remote, observed_at, now):
    fresh(observed_at, now, 30)
    need(remote.get('authority') == 'github' and remote.get('enabled') is True and
         remote.get('macPublisherEnabled') is False and not remote['published'].get('recoveryRequired'),
         '只接受唯一GitHub發布權威')
    active = remote['active']
    need(active and active['phase'] in ('services-requested', 'services-sent') and
         active['ticket'] == bundle['batchTicket'] and digest(active['plan']) == active['ticket'] and
         remote['published'] == active['publishedBefore'], '雲端發布鎖或正式基準不符')
    need(active['operation'] == active['plan']['operations'][active['index']], '操作索引被修改')
    op = active['operation']
    need(op['id'] == bundle['operationId'] and op['kind'] == 'replace', '主機操作不符')
    compiled = aws_gates.compile_guarded(bundle['servicePlan'], bundle['baseline'], bundle['safety'], now)
    need(op['service'] == compiled['service'] and op['candidate'] == {'imageId': compiled['candidateImage']} and
         op['previous'] == {'imageId': compiled['expectedImage']} and
         op['configurationSha256'] == digest(compiled['configFiles']), '主機成品與雲端批准不符')
    need(sha(bundle['documentSha256']) and active['requestSha256'] ==
         digest(ssm_contract.request_preview(compiled['ticket'], bundle['documentSha256'])), '固定SSM請求不符')
    return {'batchTicket': active['ticket'], 'serviceTicket': compiled['ticket'], 'operationId': op['id'],
            'sameSharedLockVerified': True, 'hostExecutionEnabled': False}
