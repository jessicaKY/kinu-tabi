"""Short-lived issuers for the single services workflow; no long-lived secrets.

The workflow retains the exact AWS-trusted name and uses the GCP-trusted path.
This does not change either provider's IAM policy.
"""
import base64
import datetime
import hashlib
import json
import time
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
import identity_check as google
import aws_identity_check as aws

need = google.need


def context(env, now):
    need(env.get('INPUT_ACTION') in ('準備整套發布','執行已核准批次','查核既有批次'),
         'Unknown service action')
    # Reuse all repository, immutable owner/actor IDs, manual main, first-attempt
    # and quota gates. Only the action label differs from the identity-only check.
    normalized = dict(env, INPUT_ACTION='只查身分，不部署')
    return aws.context(normalized, now)


class Identities:
    def __init__(self, env, store, *, clock=time.time, send=google.request, aws_reader=None):
        self.env, self.store, self.clock, self.send = env, store, clock, send
        self.aws_reader = aws_reader or aws.AwsReader(env, send=send, clock=clock)
        self.aws_value = self.google_value = None
        self.aws_until = self.google_until = 0

    def gate(self):
        now = int(self.clock()); run = context(self.env, now)
        state, _ = self.store.read(); active = state.get('active') or {}
        readonly=self.env.get('INPUT_ACTION')=='查核既有批次'
        recovery_source=False
        if readonly and state.get('adminWorkerReceiptRecovery',{}).get('controllerSource')==run['sourceCommit']:
            import receipt_recovery
            receipt_recovery.authorization(state,run['sourceCommit'],now)
            recovery_source=True
        before=dict(active.get('publishedBefore') or {});current=dict(state.get('published') or {})
        if readonly:
            before.pop('recoveryRequired',None);current.pop('recoveryRequired',None)
        need(state.get('authority') == 'github' and state.get('enabled') is True and
             state.get('macPublisherEnabled') is False and
             active.get('phase') in ('services-prepared','services-next','services-requested','services-sent',
                                     'services-awaiting-completion','awaiting-cohost-final','services-recovery-required') and
             (active['plan']['sourceCommit'] == run['sourceCommit'] or recovery_source) and
             (readonly or active['plan']['expiresAt'] > now) and before == current and
             (readonly or not state['published'].get('recoveryRequired')),
             'No matching active service batch for cloud credentials')
        encoded = (json.dumps(active['plan'],sort_keys=True,separators=(',',':'),allow_nan=False)+'\n').encode()
        need(hashlib.sha256(encoded).hexdigest() == active['ticket'], 'Active plan digest changed')
        return run, now

    def aws(self):
        run, now = self.gate()
        if self.aws_value is None or now + 60 >= self.aws_until:
            self.aws_value = None
            self.aws_reader.observe(run, now)
            value = self.aws_reader.verified_credentials
            need(isinstance(value,dict) and set(value) ==
                 {'AccessKeyId','SecretAccessKey','SessionToken','Expiration'}, 'Missing verified short-lived AWS session')
            expiry = datetime.datetime.fromisoformat(value['Expiration'].replace('Z','+00:00')).timestamp()
            need(now + 60 < expiry <= now + 960, 'Unexpected AWS credential lifetime')
            self.aws_value, self.aws_until = value, expiry
        return dict(self.aws_value)

    def google(self):
        _, now = self.gate()
        if self.google_value is not None and now + 60 < self.google_until:
            return self.google_value
        self.google_value = None
        parts = urlsplit(self.env.get('ACTIONS_ID_TOKEN_REQUEST_URL',''))
        need(parts.scheme == 'https' and parts.hostname and parts.hostname.endswith('.actions.githubusercontent.com') and
             not parts.username and not parts.password and parts.port in (None,443) and not parts.fragment,
             'Unexpected OIDC endpoint')
        query = [(k,v) for k,v in parse_qsl(parts.query) if k != 'audience']
        url = urlunsplit(parts._replace(query=urlencode(query+[('audience',google.AUDIENCE)])))
        token = json.loads(self.send(url, {'Authorization':'Bearer '+self.env['ACTIONS_ID_TOKEN_REQUEST_TOKEN']},limit=128000))['value']
        need(isinstance(token,str) and len(token) <= 32000 and len(token.split('.')) == 3, 'Invalid OIDC token')
        claims = json.loads(base64.urlsafe_b64decode(token.split('.')[1] + '='*(-len(token.split('.')[1])%4)))
        expected = {'iss':'https://token.actions.githubusercontent.com','aud':google.AUDIENCE,
                    'repository_id':'1410039264','repository_owner_id':'55948621','actor_id':'55948621',
                    'ref':'refs/heads/main','workflow_ref':aws.WORKFLOW_REF,'workflow':aws.WORKFLOW,
                    'event_name':'workflow_dispatch','sub':aws.SUBJECT}
        minted = int(self.clock())
        need(all(claims.get(k)==v for k,v in expected.items()) and
             type(claims.get('iat')) is int and type(claims.get('exp')) is int and
             claims['iat'] <= minted < claims['exp'] and minted-claims['iat'] <= 600,
             'OIDC claims differ from the reviewed unified workflow')
        reader = google.GoogleReader(self.env,self.send)
        sts = reader.call(google.STS_URL,None,{'audience':google.AUDIENCE,
            'grantType':'urn:ietf:params:oauth:grant-type:token-exchange',
            'requestedTokenType':'urn:ietf:params:oauth:token-type:access_token',
            'scope':'https://www.googleapis.com/auth/cloud-platform',
            'subjectTokenType':'urn:ietf:params:oauth:token-type:jwt','subjectToken':token})
        result = reader.call(google.IAM_URL,sts['access_token'],{
            'scope':['https://www.googleapis.com/auth/cloud-platform'],'lifetime':'600s'})
        expiry = datetime.datetime.fromisoformat(result['expireTime'].replace('Z','+00:00')).timestamp()
        need(minted+60 < expiry <= minted+660 and isinstance(result['accessToken'],str), 'Unexpected Google token lifetime')
        self.google_value,self.google_until=result['accessToken'],expiry
        return self.google_value
