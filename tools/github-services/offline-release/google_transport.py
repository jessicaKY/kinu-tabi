"""Fixed Cloud Run transport. Access tokens stay in memory; writes need cloud intent.

The caller supplies the approved short-lived token issuer and the shared GitHub
store. This module cannot change IAM, create services, build, upload or roll back.
"""
import hashlib
import json
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

from common import need, digest, sha, Stop
from evidence_store import canonical
import mcp_plan as mcp

SERVICE_URL = 'https://run.googleapis.com/v2/' + mcp.SERVICE
REGISTRY_URL='https://artifactregistry.googleapis.com/v1/projects/'+mcp.PROJECT+'/locations/asia-east1/repositories/kinu-mcp-test/dockerImages/transport%40sha256%3A'
OPERATIONS = 'projects/' + mcp.PROJECT + '/locations/asia-east1/operations/'


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise Stop('Cloud request redirected; state retained')


def send_once(url, headers, *, method='GET', data=None, limit=512000):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect(),
        urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    try:
        with opener.open(urllib.request.Request(url, headers=headers, method=method, data=data), timeout=30) as response:
            raw = response.read(limit+1)
            need(response.status == 200 and len(raw) <= limit, 'Cloud response invalid or too large')
            return raw
    except (urllib.error.URLError, TimeoutError, OSError):
        raise Stop('Cloud request failed; inspect existing operation before any write') from None


class GoogleServiceIO:
    def __init__(self, issue_token, store, *, send=send_once, clock=time.time):
        self.issue_token, self.store, self.send = issue_token, store, send
        self.clock = clock

    def call(self, url, method='GET', body=None):
        valid_operation = re.fullmatch(re.escape('https://run.googleapis.com/v2/'+OPERATIONS)+r'[A-Za-z0-9_-]{1,160}', url)
        valid_image=re.fullmatch(re.escape(REGISTRY_URL)+r'[0-9a-f]{64}',url)
        need((method == 'GET' and body is None and (url == SERVICE_URL or valid_operation or valid_image)) or
             (method == 'PATCH' and url.startswith(SERVICE_URL+'?') and body is not None), 'Cloud endpoint outside scope')
        token = self.issue_token()
        need(isinstance(token,str) and 10 <= len(token) <= 16000 and not any(c.isspace() for c in token), 'Invalid short-lived token')
        raw = self.send(url, {'Authorization':'Bearer '+token,'Content-Type':'application/json'},
                        method=method, data=None if body is None else canonical(body), limit=512000)
        value = json.loads(raw)
        need(isinstance(value,dict), 'Cloud response must be an object')
        return value

    def observe_mcp(self):
        value = self.call(SERVICE_URL)
        need(value.get('name') == mcp.SERVICE, 'Cloud service identity mismatch')
        return value

    def verify_registry_image(self,image):
        need(mcp.image(image),'Registry image outside fixed repository')
        value=self.call(REGISTRY_URL+image.removeprefix(mcp.IMAGE_PREFIX))
        need(value.get('uri')==image,'Registry candidate image missing or changed')
        return {'image':image,'present':True}

    def patch_mcp(self, request):
        need(set(request) == {'method','url','query','body'} and request['method']=='PATCH' and
             request['url']==SERVICE_URL, 'Unapproved Cloud Run request')
        mask = request['query'].get('updateMask')
        need(request['query'] == ({'updateMask':'template,traffic','allowMissing':False,'forceNewRevision':False}
             if mask=='template,traffic' else {'updateMask':'traffic','allowMissing':False}), 'Cloud update scope changed')
        state,_ = self.store.read()
        active = state.get('active') or {}
        now=int(self.clock())
        need(state.get('authority')=='github' and state.get('enabled') is True and
             state.get('macPublisherEnabled') is False and not state['published'].get('recoveryRequired'), 'Shared authority unavailable')
        need(active.get('phase')=='services-requested' and sha(active.get('ticket')) and
             digest(active['plan'])==active['ticket'] and active['plan']['operations'][active['index']]==active['operation'] and
             active['plan']['expiresAt']>now and active['publishedBefore']==state['published'] and
             0<=now-active['requestedAt']<=60 and
             active['operation']['service']=='mcp' and active['requestSha256']==digest(request), 'Cloud write lacks matching durable intent')
        op = active['operation']
        body = request['body']
        need(body.get('name')==mcp.SERVICE and isinstance(body.get('etag'),str) and body['etag'], 'Missing fixed service or etag')
        expected_fields = {'name','etag','template','traffic'} if op['kind']=='stage' else {'name','etag','traffic'}
        need(set(body)==expected_fields and mask==('template,traffic' if op['kind']=='stage' else 'traffic'), 'Operation kind mismatch')
        if op['kind']=='stage':
            need(body['template']['revision']==op['candidate']['revision'] and
                 body['template']['containers'][0]['image']==op['candidate']['image'] and
                 body['template']['serviceAccount']==mcp.RUNTIME, 'Stage identity mismatch')
        # The compiler and ProviderDriver validate the entire protected template;
        # this transport independently requires its exact recorded request digest.
        query=urllib.parse.urlencode({k:str(v).lower() if isinstance(v,bool) else v for k,v in request['query'].items()})
        result=self.call(SERVICE_URL+'?'+query,'PATCH',body)
        need(re.fullmatch(re.escape(OPERATIONS)+r'[A-Za-z0-9_-]{1,160}',result.get('name','')), 'Cloud operation result missing; never resend')
        return result

    def get_mcp_operation(self, name):
        need(re.fullmatch(re.escape(OPERATIONS)+r'[A-Za-z0-9_-]{1,160}',name), 'Operation outside approved service region')
        value=self.call('https://run.googleapis.com/v2/'+name)
        need(value.get('name')==name, 'Operation response mismatch')
        return value

    def probe_mcp(self, compiled, now):
        snapshot=self.observe_mcp()
        mcp.verify_candidate(compiled,snapshot)
        need(mcp.observed_traffic(snapshot)==mcp.traffic_rows(compiled['stagedTraffic']), 'Traffic changed before candidate probe')
        rows=[r for r in snapshot['trafficStatuses'] if r.get('revision')==compiled['candidateRevision'] and r.get('tag')==compiled['tag']]
        need(len(rows)==1 and rows[0].get('percent',0)==0, 'Missing isolated candidate endpoint')
        url=urllib.parse.urlsplit(rows[0]['uri'])
        base=urllib.parse.urlsplit(snapshot['uri'])
        need(url.scheme==base.scheme=='https' and base.hostname and base.hostname.endswith('.run.app') and
             url.hostname==compiled['tag']+'---'+base.hostname and url.port in (None,443) and
             not url.username and not url.password and not url.query and not url.fragment and url.path in ('','/'), 'Unexpected candidate probe destination')
        # Public health GET receives no Google credential and cannot create work.
        raw=self.send(urllib.parse.urlunsplit(url._replace(path='/health')),{},limit=16000)
        health=json.loads(raw)
        need(health.get('status')=='ok' and health.get('productionVersion')=='2.0.0' and
             health.get('mcpEndpoint')=='/catalog/mcp', 'Candidate health failed')
        report={'revision':compiled['candidateRevision'],'image':compiled['candidateImage'],
                'healthSha256':hashlib.sha256(raw).hexdigest(),'checkedAt':now,'method':'GET','path':'/health'}
        return {'ticket':compiled['ticket'],'revision':compiled['candidateRevision'],'image':compiled['candidateImage'],
                'checkedAt':now,'passed':True,'reportSha256':digest(report),'sideEffectsDisabled':True}
