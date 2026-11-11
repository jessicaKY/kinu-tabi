"""Manual GitHub identity check. No Cloud Run mutation or deployment API exists here."""
import copy
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.parse import urlsplit, parse_qsl, urlencode, urlunsplit

# In the saved repository this sibling is the already reviewed frontend controller.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'github-cd'))
from core import need, Stop, canonical
from adapters import request
from store import Store

REPO = 'jessicaKY/kinu-tabi'
PLAN = '04842dcfb74292963cc099e505c78156f18d5630465b7165458269ff6f7553d8'
PROJECT = 'project-b089868a-2341-4678-b6d'
PUBLISHER = 'kinu-github-publisher@' + PROJECT + '.iam.gserviceaccount.com'
RUNTIME = 'kinu-mcp-runtime@' + PROJECT + '.iam.gserviceaccount.com'
PROVIDER = 'projects/231806797310/locations/global/workloadIdentityPools/kinu-github-cd/providers/github'
AUDIENCE = '//iam.googleapis.com/' + PROVIDER
SERVICE = 'projects/' + PROJECT + '/locations/asia-east1/services/kinu-tabi-mcp-test'
SERVICE_URL = 'https://run.googleapis.com/v2/' + SERVICE + '?' + urlencode({
    'fields': 'name,latestReadyRevision,latestCreatedRevision,reconciling,trafficStatuses,template(serviceAccount,containers(image))'})
REGISTRY = 'projects/' + PROJECT + '/locations/asia-east1/repositories/kinu-mcp-test'
REGISTRY_URL = 'https://artifactregistry.googleapis.com/v1/' + REGISTRY + '?fields=name,format'
STS_URL = 'https://sts.googleapis.com/v1/token'
IAM_URL = 'https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/' + PUBLISHER + ':generateAccessToken'


def context(env, now):
    expected = {'GITHUB_ACTIONS': 'true', 'GITHUB_EVENT_NAME': 'workflow_dispatch',
        'GITHUB_REPOSITORY': REPO, 'GITHUB_REPOSITORY_ID': '1410039264',
        'GITHUB_REPOSITORY_OWNER_ID': '55948621', 'GITHUB_REF': 'refs/heads/main',
        'GITHUB_ACTOR_ID': '55948621', 'GITHUB_ACTOR': 'jessicaKY',
        'GITHUB_TRIGGERING_ACTOR': 'jessicaKY', 'GITHUB_RUN_ATTEMPT': '1',
        'GITHUB_WORKFLOW_REF': REPO + '/.github/workflows/services-cd.yml@refs/heads/main',
        'INPUT_CONFIRM': 'true', 'INPUT_ACTION': '只查身分，不部署'}
    need(all(env.get(k) == v for k, v in expected.items()), '僅接受本人在main手動查核，不接受重跑或其他操作')
    need(re.fullmatch('[0-9a-f]{40}', env.get('GITHUB_SHA', '')) is not None and
         re.fullmatch('[1-9][0-9]{0,19}', env.get('GITHUB_RUN_ID', '')) is not None, '執行版本或編號不符')
    quota = json.loads(env.get('INPUT_QUOTA', '{}'))
    need(set(quota) == {'checkedAt', 'computeUsedUSD', 'computeLimitUSD', 'noPaidOverage'}, '先查本次GitHub額度')
    need(type(quota['checkedAt']) is int and 0 <= now - quota['checkedAt'] <= 3600 and
         type(quota['computeUsedUSD']) in (int, float) and 0 <= quota['computeUsedUSD'] < 9.5 and
         quota['computeLimitUSD'] == 12 and quota['noPaidOverage'] is True, '額度未知、過期或超過預留界線')
    return {'id': int(env['GITHUB_RUN_ID']), 'attempt': 1, 'actor': env['GITHUB_ACTOR'],
            'sourceCommit': env['GITHUB_SHA'], 'quota': quota}


class GoogleReader:
    """Tokens stay in memory. Only token issuance POSTs and two fixed metadata GETs."""
    def __init__(self, env, send=request):
        self.env, self.send = env, send

    def call(self, url, token, body=None):
        need((body is None and url in (SERVICE_URL, REGISTRY_URL)) or
             (body is not None and url in (STS_URL, IAM_URL)), '不允許的Google操作')
        headers = {'Content-Type': 'application/json'}
        if token: headers['Authorization'] = 'Bearer ' + token
        return json.loads(self.send(url, headers, method='POST' if body is not None else 'GET',
                                    data=canonical(body) if body is not None else None, limit=128000))

    def observe(self):
        parts = urlsplit(self.env.get('ACTIONS_ID_TOKEN_REQUEST_URL', ''))
        need(parts.scheme == 'https' and parts.hostname is not None and
             parts.hostname.endswith('.actions.githubusercontent.com') and
             not parts.username and not parts.password and parts.port in (None, 443) and
             not parts.fragment, 'GitHub短期身分網址不符')
        query = [(k, v) for k, v in parse_qsl(parts.query) if k != 'audience']
        oidc_url = urlunsplit(parts._replace(query=urlencode(query + [('audience', AUDIENCE)])))
        oidc = json.loads(self.send(oidc_url, {'Authorization': 'Bearer ' +
            self.env['ACTIONS_ID_TOKEN_REQUEST_TOKEN']}, limit=128000))['value']
        sts = self.call(STS_URL, None, {'audience': AUDIENCE,
            'grantType': 'urn:ietf:params:oauth:grant-type:token-exchange',
            'requestedTokenType': 'urn:ietf:params:oauth:token-type:access_token',
            'scope': 'https://www.googleapis.com/auth/cloud-platform',
            'subjectTokenType': 'urn:ietf:params:oauth:token-type:jwt', 'subjectToken': oidc})
        access = self.call(IAM_URL, sts['access_token'], {
            'scope': ['https://www.googleapis.com/auth/cloud-platform'], 'lifetime': '600s'})['accessToken']
        return self.call(SERVICE_URL, access), self.call(REGISTRY_URL, access)


def verify_service(service, registry, published):
    mcp = published['mcpDeployment']
    revision = SERVICE + '/revisions/' + mcp['revision']
    need(service['name'] == SERVICE and not service.get('reconciling') and
         service['latestReadyRevision'] == revision and service['latestCreatedRevision'] == revision,
         'MCP版本已變或正在更新，先查狀態')
    need(service['template']['serviceAccount'] == RUNTIME and
         service['template']['containers'] == [{'image': mcp['image']}], 'MCP映像或執行身分不符')
    traffic = service['trafficStatuses']
    need(sum(t.get('percent', 0) for t in traffic) == 100 and
         all(t.get('percent', 0) == 0 or t.get('revision') == mcp['revision'] for t in traffic), '流量不符')
    need(registry == {'name': REGISTRY, 'format': 'DOCKER'}, '映像庫不符')
    return {'revision': mcp['revision'], 'image': mcp['image'], 'trafficPercent': 100,
            'publisher': PUBLISHER, 'serviceRead': True, 'registryRead': True}


def check(store, reader, run, now):
    state, version = store.read()
    need(state.get('version') == 1 and state.get('enabled') is True and
         state.get('authority') == 'github' and state.get('macPublisherEnabled') is False,
         '共用發布狀態不符')
    need(state['active'] is None and not state['published'].get('recoveryRequired'), '共用鎖使用中，不能插隊')
    proof = state.get('serviceIdentities', {}).get('GCP-CD-01', {})
    need(proof.get('passed') is True and proof.get('planSha256') == PLAN and
         proof.get('publisher') == PUBLISHER and proof.get('userManagedKeys') == 0, '尚未完成指定身分設定查核')
    baseline = copy.deepcopy(state['published'])
    lock = {'phase': 'service-identity-check', 'plan': 'GCP-CD-01', 'run': run, 'startedAt': now}
    state['active'] = lock
    store.write(version, state, 'Reserve shared lock for read-only GCP identity check')
    # If any network/read check fails, leave the lock and evidence intact for inspection.
    # No finally block may silently release an ambiguous transaction.
    service, registry = reader.observe()
    result = verify_service(service, registry, baseline)
    state, version = store.read()
    need(state['active'] == lock and state['published'] == baseline, '鎖或正式紀錄已變，停止保存')
    result.update(passed=True, githubOidcExchangeTested=True, plan='GCP-CD-01', planSha256=PLAN,
                  checkedAt=now, run=run, deployed=False, trafficChanged=False,
                  newPaidResources=0, authorizationMutationTested=False)
    state.setdefault('serviceIdentityChecks', []).append(result)
    state['active'] = None
    store.write(version, state, 'Complete read-only GCP identity check; no deployment')
    return result


def main():
    try:
        now = int(time.time())
        run = context(os.environ, now)
        result = check(Store(os.environ['GH_TOKEN']), GoogleReader(os.environ), run, now)
    except Exception:
        # Never serialize credentials, HTTP error bodies, locals, or token responses.
        print('身分查核未完成。請讀取本次共用鎖及平台狀態；不要直接重跑或強制解除。')
        return 1
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == '__main__':
    sys.exit(main())
