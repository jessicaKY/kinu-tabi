"""One approved AWS-CD-01 setup attempt; no deployment or automatic retry.

The supervisor reserves/rechecks the existing GitHub coordination lock before
invocation. The envelope binds that reservation; it is not a remote lock client.
"""
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from review_identity import digest, need, observe, preflight, readback

APPROVED_SHA = '766dc036778d16d63929591ae70d458f9decfe22fb5c6257a767e417cd3c9fe3'
OWNER = '01a1cd22-a544-7061-aeda-40b0d9543d85'

def apply_once(iam, ssm, sts, candidate, document, reservation, journal_path, now):
    need(digest(candidate) == APPROVED_SHA, '候選不同於本人批准版本')
    need(reservation['owner'] == OWNER and reservation['plan'] == 'AWS-CD-01'
         and reservation['planSha256'] == APPROVED_SHA
         and reservation['phase'] == 'service-identity-setup'
         and reservation['approved'] is True, '共用鎖批次不符')
    age = now - datetime.fromisoformat(reservation['startedAtUTC']).timestamp()
    need(0 <= age <= 600, '鎖查核期限已過；先查核狀態，不直接重跑')
    before = observe(iam, ssm, sts)
    plan = preflight(before, candidate, document)
    # Exclusive creation prevents resending an attempt after an unknown response.
    path = Path(journal_path)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as journal:
        def record(value):
            journal.write(json.dumps(value, sort_keys=True) + '\n')
            journal.flush(); os.fsync(journal.fileno())
        record({'phase': 'preflight-passed', 'reservation': reservation,
                'observedSha256': digest(before)})
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try: os.fsync(directory)
        finally: os.close(directory)
        calls = {'iam.CreateOpenIDConnectProvider': iam.create_open_id_connect_provider,
                 'iam.CreateRole': iam.create_role,
                 'iam.PutRolePolicy': iam.put_role_policy,
                 'ssm.CreateDocument': ssm.create_document}
        for step, action in enumerate(plan['actionsPreview'], 1):
            parameters = dict(action['parameters'])
            for key in ('AssumeRolePolicyDocument', 'PolicyDocument', 'Content'):
                if key in parameters:
                    parameters[key] = json.dumps(parameters[key], sort_keys=True)
            record({'phase': 'requested', 'step': step, 'api': action['api']})
            try:
                calls[action['api']](**parameters)
            except Exception:
                record({'phase': 'outcome-unconfirmed', 'step': step})
                raise
            record({'phase': 'response-received', 'step': step})
        record({'phase': 'configuration-readback-required'})
    after = observe(iam, ssm, sts)
    result = readback(after, candidate, document)
    return {'observedAtUTC': datetime.now(timezone.utc).isoformat(),
            'reservation': reservation, 'observed': after,
            'result': dict(result, setupRequestsAcknowledged=4,
                           writesDuringReadback=0, sharedLockCompletionRequired=True)}
