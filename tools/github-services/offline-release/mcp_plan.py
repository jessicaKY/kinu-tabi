"""Step 6: Cloud Run request compiler and observation checks, OFFLINE ONLY.

Request objects are inert data. There is intentionally no HTTP adapter or CLI sender.
Full runtime snapshots may contain sensitive configuration: keep request bodies in
memory; archive only the reviewed fingerprint/summary, never raw templates.
"""
import copy
import re
from common import Stop, need, digest, sha, fresh, evidence, exact

PROJECT = 'project-b089868a-2341-4678-b6d'
SERVICE_ID = 'kinu-tabi-mcp-test'
SERVICE = 'projects/' + PROJECT + '/locations/asia-east1/services/' + SERVICE_ID
RUNTIME = 'kinu-mcp-runtime@' + PROJECT + '.iam.gserviceaccount.com'
IMAGE_PREFIX = 'asia-east1-docker.pkg.dev/' + PROJECT + '/kinu-mcp-test/transport@sha256:'
REVISION_TYPE = 'TRAFFIC_TARGET_ALLOCATION_TYPE_REVISION'


def image(value):
    return isinstance(value, str) and value.startswith(IMAGE_PREFIX) and sha(value[len(IMAGE_PREFIX):])


def revision(value):
    return isinstance(value, str) and len(value) <= 63 and re.fullmatch(
        SERVICE_ID + r'-[a-z0-9](?:[a-z0-9-]*[a-z0-9])?', value) is not None


def target(rev, percent, tag=None):
    item = {'type': REVISION_TYPE, 'revision': rev, 'percent': percent}
    if tag:
        item['tag'] = tag
    return item


def observed_traffic(snapshot):
    # URI is an output-only field; retain all routing fields for exact comparison.
    return traffic_rows([{k: v for k, v in row.items() if k != 'uri'} for row in snapshot['trafficStatuses']])


def traffic_rows(rows):
    # ProtoJSON omits zero-valued scalars. Missing percent means zero, not unknown.
    result = []
    for row in rows:
        item = dict(row)
        item.setdefault('percent', 0)
        need(type(item['percent']) is int and 0 <= item['percent'] <= 100, '流量比例不符')
        result.append(item)
    return sorted(result, key=lambda row: (row.get('revision', ''), row.get('tag', '')))


def stable(snapshot):
    need(snapshot['name'] == SERVICE and snapshot.get('reconciling', False) is False and
         snapshot['terminalCondition']['state'] == 'CONDITION_SUCCEEDED' and
         snapshot['generation'] == snapshot['observedGeneration'], 'Cloud Run尚未穩定或服務不符')
    need(isinstance(snapshot['etag'], str) and bool(snapshot['etag']), '缺少服務版本etag')
    template = snapshot['template']
    need(template['serviceAccount'] == RUNTIME and len(template['containers']) == 1 and
         image(template['containers'][0]['image']), '執行身分或映像範圍不符')


def protected(snapshot):
    """Include unknown configuration fields, not just today's known config keys."""
    value = copy.deepcopy(snapshot)
    for key in ('etag', 'generation', 'observedGeneration', 'updateTime', 'reconciling',
                'terminalCondition', 'conditions', 'latestReadyRevision',
                'latestCreatedRevision', 'traffic', 'trafficStatuses', 'lastModifier', 'urls'):
        value.pop(key, None)
    value['template'].pop('revision', None)
    value['template']['containers'][0].pop('image', None)
    return value


def compile_candidate(plan, snapshot, now):
    exact(plan, 'version sourceCommit image baselineSha256 createdAt expiresAt ciEvidence '
                'archiveEvidence restoreEvidence compatibilityEvidence quotaEvidence')
    need(plan['version'] == 1 and sha(plan['sourceCommit'], 40) and image(plan['image']),
         '候選識別不符；只接受限定庫的不可變映像')
    fresh(plan['createdAt'], now, 3600)
    need(type(plan['expiresAt']) is int and now < plan['expiresAt'] <= plan['createdAt'] + 3600,
         '候選已過期')
    for key in ('ciEvidence', 'archiveEvidence', 'restoreEvidence', 'compatibilityEvidence', 'quotaEvidence'):
        evidence(plan[key])
    # Hash pointers alone are not proof: the future live adapter must resolve all
    # evidence against trusted collectors before dispatch. No caller booleans suffice.
    need(plan['baselineSha256'] == digest(snapshot), '候選基準不符')
    stable(snapshot)
    old = snapshot['latestReadyRevision'].removeprefix(SERVICE + '/revisions/')
    need(revision(old) and snapshot['latestCreatedRevision'] == SERVICE + '/revisions/' + old and
         snapshot['template']['revision'] == old, '現行revision不一致')
    rows = snapshot['traffic']
    old_tag = rows[0].get('tag') if len(rows) == 1 else None
    need(old_tag is None or (re.fullmatch(SERVICE_ID+r'-cd-[0-9a-f]{20}', old) and
         old_tag == 'cd-' + old.removeprefix(SERVICE_ID+'-cd-')[:12]),
         '既有標籤不屬於本發布器，須另審')
    traffic = [target(old, 100, old_tag)]
    need(traffic_rows(snapshot['traffic']) == traffic_rows(traffic) and observed_traffic(snapshot) == traffic_rows(traffic),
         '本候選只處理單一固定revision的100%流量；其他配置須另審')
    need(plan['image'] != snapshot['template']['containers'][0]['image'], '同一映像不能冒充新版本驗收')
    ticket = digest(plan)
    candidate = SERVICE_ID + '-cd-' + ticket[:20]
    tag = 'cd-' + ticket[:12]
    template = copy.deepcopy(snapshot['template'])
    template['revision'] = candidate
    template['containers'][0]['image'] = plan['image']
    staged = traffic + [target(candidate, 0, tag)]
    request = {'method': 'PATCH', 'url': 'https://run.googleapis.com/v2/' + SERVICE,
               'query': {'updateMask': 'template,traffic', 'allowMissing': False,
                         'forceNewRevision': False},
               'body': {'name': SERVICE, 'etag': snapshot['etag'], 'template': template, 'traffic': staged}}
    return {'mode': 'offline-preparation', 'ticket': ticket, 'previousRevision': old,
            'candidateRevision': candidate, 'candidateImage': plan['image'], 'tag': tag,
            'protectedSha256': digest(protected(snapshot)), 'stagedTraffic': staged,
            'promotedTraffic': [target(candidate, 100, tag)], 'stageRequest': request,
            'stageRequestSha256': digest(request), 'expiresAt': plan['expiresAt']}


def verify_candidate(compiled, snapshot):
    stable(snapshot)
    rev = SERVICE + '/revisions/' + compiled['candidateRevision']
    need(snapshot['latestCreatedRevision'] == rev and snapshot['latestReadyRevision'] == rev and
         snapshot['template']['revision'] == compiled['candidateRevision'] and
         snapshot['template']['containers'][0]['image'] == compiled['candidateImage'], '候選版本或映像不符')
    need(digest(protected(snapshot)) == compiled['protectedSha256'], '核准以外的服務設定改變')


def promote_preview(compiled, snapshot, probe, now):
    verify_candidate(compiled, snapshot)
    need(now < compiled['expiresAt'], '候選已過期')
    need(traffic_rows(snapshot['traffic']) == traffic_rows(compiled['stagedTraffic']) and
         observed_traffic(snapshot) == traffic_rows(compiled['stagedTraffic']), '候選驗收前正式流量已變')
    exact(probe, 'ticket revision image checkedAt passed reportSha256 sideEffectsDisabled')
    fresh(probe['checkedAt'], now)
    need(probe['ticket'] == compiled['ticket'] and probe['revision'] == compiled['candidateRevision'] and
         probe['image'] == compiled['candidateImage'] and probe['passed'] is True and
         probe['sideEffectsDisabled'] is True, '缺少同一候選的無副作用檢查')
    evidence(probe['reportSha256'])
    return {'method': 'PATCH', 'url': 'https://run.googleapis.com/v2/' + SERVICE,
            'query': {'updateMask': 'traffic', 'allowMissing': False},
            'body': {'name': SERVICE, 'etag': snapshot['etag'], 'traffic': compiled['promotedTraffic']}}


def verify_promoted(compiled, snapshot):
    verify_candidate(compiled, snapshot)
    need(traffic_rows(snapshot['traffic']) == traffic_rows(compiled['promotedTraffic']) and
         observed_traffic(snapshot) == traffic_rows(compiled['promotedTraffic']), '正式流量尚未全部指向核准版本')
    return {'ticket': compiled['ticket'], 'revision': compiled['candidateRevision'],
            'image': compiled['candidateImage'], 'metadataPassed': True,
            'businessAcceptanceComplete': False}
