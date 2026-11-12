"""Manual AWS OIDC exchange and fixed document read. No SendCommand or IAM write."""
import base64
import copy
from contextlib import contextmanager
import hashlib
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import time
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
import identity_check as shared

PLAN = '766dc036778d16d63929591ae70d458f9decfe22fb5c6257a767e417cd3c9fe3'
ACCOUNT = '478815938270'
REGION = 'ap-east-2'
ROLE = 'kinu-github-services-publisher'
DOCUMENT = 'KinuPublishApprovedService'
DOC_SHA = '61da3f11dea9fb7da82d16c52f0bc314fee3fa05c71d3e0abcd2ff8c130ec833'
WORKFLOW = 'KINU AWS service release'
WORKFLOW_REF = shared.REPO + '/.github/workflows/services-cd.yml@refs/heads/main'
SUBJECT = 'repo:jessicaKY@55948621/kinu-tabi@1410039264:ref:refs/heads/main'
need = shared.need

@contextmanager
def memory_json_handle(body):
    need(hasattr(os, 'memfd_create'), '此流程只支援Linux匿名記憶體檔案')
    data=json.dumps(body).encode()
    need(len(data)<=64000, 'AWS參數過大')
    fd=os.memfd_create('kinu-aws-input',os.MFD_CLOEXEC)
    try:
        os.fchmod(fd,0o600)
        need(os.write(fd,data)==len(data),'AWS參數未完整寫入')
        os.lseek(fd,0,os.SEEK_SET)
        yield fd
    finally:os.close(fd)

def context(env, now):
    need(env.get('GITHUB_WORKFLOW') == WORKFLOW and env.get('GITHUB_WORKFLOW_REF') == WORKFLOW_REF,
         'AWS流程名稱或來源不符')
    # Reuse the reviewed actor/ref/manual-run/quota gate, with an exact AWS path check above.
    normalized = dict(env, GITHUB_WORKFLOW_REF=shared.REPO+'/.github/workflows/services-cd.yml@refs/heads/main')
    return shared.context(normalized, now)

def token_claims(token, now):
    need(isinstance(token, str) and len(token) <= 32000, 'OIDC格式不符')
    parts = token.split('.'); need(len(parts) == 3, 'OIDC格式不符')
    claims = json.loads(base64.urlsafe_b64decode(parts[1] + '=' * (-len(parts[1]) % 4)))
    expected = {'iss': 'https://token.actions.githubusercontent.com', 'aud': 'sts.amazonaws.com',
        'sub': SUBJECT, 'repository_id': '1410039264', 'repository_owner_id': '55948621',
        'actor_id': '55948621', 'ref': 'refs/heads/main', 'workflow': WORKFLOW,
        'workflow_ref': WORKFLOW_REF, 'event_name': 'workflow_dispatch'}
    need(all(claims.get(k) == v for k,v in expected.items()), 'OIDC聲明與批准來源不符')
    need(type(claims.get('exp')) is int and type(claims.get('iat')) is int
         and claims['iat'] <= now < claims['exp'] and now-claims['iat'] <= 600, 'OIDC已過期或時間不符')
    # This local decode is only a scope guard; AWS STS verifies the signature.

class AwsReader:
    def __init__(self, env, send=shared.request, run=subprocess.run, json_handle=memory_json_handle, *, clock=time.time):
        self.env, self.send, self.run, self.json_handle = env, send, run, json_handle
        self.clock = clock
        self.stage = 'not-started'
        self.verified_credentials = None

    def cli(self, service, operation, body, credentials=None):
        need((service,operation) in {('sts','assume-role-with-web-identity'),
             ('sts','get-caller-identity'),('ssm','get-document')}, 'AWS操作不在唯讀範圍')
        if operation == 'get-document':
            need(body == {'Name':DOCUMENT,'DocumentVersion':'2','DocumentFormat':'JSON'}, '只讀固定文件')
        elif operation == 'get-caller-identity':
            need(body == {}, '身分查詢參數不符')
        else:
            need(set(body) == {'RoleArn','RoleSessionName','WebIdentityToken','DurationSeconds'}
                 and body['RoleArn'] == f'arn:aws:iam::{ACCOUNT}:role/{ROLE}'
                 and body['DurationSeconds'] == 900
                 and re.fullmatch(r'kinu-identity-[1-9][0-9]{0,19}', body['RoleSessionName']) is not None,
                 '固定角色／會話範圍不符')
        need((operation == 'assume-role-with-web-identity') == (credentials is None), '憑證來源不符')
        env = {k:self.env[k] for k in ('PATH','HOME','LANG') if k in self.env}
        env.update(AWS_CONFIG_FILE='/dev/null', AWS_SHARED_CREDENTIALS_FILE='/dev/null',
            AWS_EC2_METADATA_DISABLED='true', AWS_MAX_ATTEMPTS='1', AWS_RETRY_MODE='standard',
            AWS_PAGER='', AWS_CLI_AUTO_PROMPT='off', AWS_DEFAULT_REGION=REGION)
        if credentials:
            env.update(AWS_ACCESS_KEY_ID=credentials['AccessKeyId'],
                AWS_SECRET_ACCESS_KEY=credentials['SecretAccessKey'],AWS_SESSION_TOKEN=credentials['SessionToken'])
        command = ['aws',service,operation,'--region',REGION,'--output','json','--no-cli-pager',
                   '--cli-connect-timeout','10','--cli-read-timeout','20']
        if operation == 'assume-role-with-web-identity': command.append('--no-sign-request')
        # Linux anonymous memory: seekable for CLI parsing, no disk file or token argv.
        # /dev/stdin failed real AWS CLI parsing and is deliberately not used.
        with self.json_handle(body) as fd:
            p = self.run(command+['--cli-input-json',f'file:///proc/self/fd/{fd}'],
                         pass_fds=(fd,), capture_output=True, text=True, timeout=45, env=env)
        need(p.returncode == 0 and len(p.stdout) <= 128000, 'AWS身分查核失敗，保留鎖並查明')
        return json.loads(p.stdout)

    def observe(self, run, now):
        self.verified_credentials = None
        self.stage = 'token-url'
        parts = urlsplit(self.env.get('ACTIONS_ID_TOKEN_REQUEST_URL',''))
        need(parts.scheme == 'https' and parts.hostname and
             parts.hostname.endswith('.actions.githubusercontent.com') and
             not parts.username and not parts.password and parts.port in (None,443) and not parts.fragment,
             'GitHub OIDC網址不符')
        query = [(k,v) for k,v in parse_qsl(parts.query) if k != 'audience']
        url = urlunsplit(parts._replace(query=urlencode(query+[('audience','sts.amazonaws.com')])))
        self.stage = 'token-request'
        oidc = json.loads(self.send(url, {'Authorization':'Bearer '+self.env['ACTIONS_ID_TOKEN_REQUEST_TOKEN']},limit=128000))['value']
        self.stage = 'token-claims'
        # The token is minted after acquiring the GitHub lock and requesting it.
        # Validate against the current clock, not the earlier workflow-start time.
        token_claims(oidc, int(self.clock()))
        session = 'kinu-identity-'+str(run['id'])
        self.stage = 'sts-exchange'
        assumed = self.cli('sts','assume-role-with-web-identity', {
            'RoleArn':f'arn:aws:iam::{ACCOUNT}:role/{ROLE}', 'RoleSessionName':session,
            'WebIdentityToken':oidc,'DurationSeconds':900})
        expected = f'arn:aws:sts::{ACCOUNT}:assumed-role/{ROLE}/{session}'
        need(assumed['AssumedRoleUser']['Arn'] == expected, '取得角色不符')
        credentials = assumed['Credentials']
        self.stage = 'caller-readback'
        caller = self.cli('sts','get-caller-identity',{},credentials)
        need(caller['Account'] == ACCOUNT and caller['Arn'] == expected, 'AWS帳戶或身分不符')
        self.stage = 'document-readback'
        doc = self.cli('ssm','get-document',{'Name':DOCUMENT,'DocumentVersion':'2','DocumentFormat':'JSON'},credentials)
        actual = hashlib.sha256(shared.canonical(json.loads(doc['Content']))).hexdigest()
        need(doc['Name'] == DOCUMENT and doc['DocumentVersion'] == '2' and doc['DocumentType'] == 'Command'
             and doc['Status'] == 'Active' and actual == DOC_SHA
             and doc.get('AttachmentsContent',[]) == [] and doc.get('Requires',[]) == [], '固定SSM文件不符')
        # Kept in memory for the unified fixed-document transport, never returned
        # in the receipt, environment outputs, logs or workflow artifacts.
        self.verified_credentials = credentials
        return {'account':ACCOUNT,'role':ROLE,'document':DOCUMENT,'documentSha256':actual,
                'githubOidcExchangeTested':True,'fixedDocumentRead':True,
                'sendCommandTested':False,'hostInstalled':False,'deployed':False,'trafficChanged':False}

def check(store, reader, run, now):
    state, version = store.read()
    need(state.get('version') == 1 and state.get('enabled') is True and state.get('authority') == 'github'
         and state.get('macPublisherEnabled') is False, '共用權威不符')
    need(state['active'] is None and not state['published'].get('recoveryRequired'), '共用鎖使用中')
    proof = state.get('serviceIdentities',{}).get('AWS-CD-01',{})
    need(proof.get('configurationReadbackPassed') is True and proof.get('candidateSha256') == PLAN,
         'AWS-CD-01尚未完整設定')
    baseline = copy.deepcopy(state['published'])
    need(baseline['sourceCommit'] == run['sourceCommit'], '執行來源尚未登記為目前版本')
    lock = {'phase':'service-identity-check','plan':'AWS-CD-01','run':run,'startedAt':now}
    state['active'] = lock
    store.write(version,state,'Reserve shared lock for read-only AWS OIDC check')
    result = reader.observe(run,now)
    state,version = store.read()
    need(state['active'] == lock and state['published'] == baseline, '共用狀態已變，保留鎖')
    result.update(passed=True,plan='AWS-CD-01',candidateSha256=PLAN,run=run,checkedAt=now)
    state.setdefault('serviceIdentityChecks',[]).append(result)
    state['active'] = None
    store.write(version,state,'Complete AWS OIDC and fixed document check; no deployment')
    final,_ = store.read()
    need(final['active'] is None and final['serviceIdentityChecks'][-1] == result, '完成回應未確認，先查核')
    return result

def main():
    reader = None
    try:
        now=int(time.time());run=context(os.environ,now)
        reader=AwsReader(os.environ)
        result=check(shared.Store(os.environ['GH_TOKEN']),reader,run,now)
    except Exception:
        stage=reader.stage if reader is not None else 'context'
        print('AWS身分查核未完成；階段='+stage+'；保留共用鎖，先查核，不重送或強制解除。')
        return 1
    print(json.dumps(result,ensure_ascii=False,sort_keys=True));return 0

if __name__ == '__main__':sys.exit(main())
