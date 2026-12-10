"""Fixed private-repository transport for service state and CI readback only."""
import json
import re
import ssl
import urllib.error
import urllib.request
from common import need, Stop
from evidence_store import canonical
from shared_store import PREFIX,STATE,BRANCH
from remote_evidence import MissingEvidence


class GithubFailure(Stop):
    """Only bounded diagnostic metadata; never retain provider response text."""
    def __init__(self,method,resource,status=None):
        super().__init__('GitHub request stopped; inspect existing state')
        self.method=method if method in ('GET','PUT','POST','PATCH') else 'unknown'
        self.resource=resource if resource in ('evidence','state','other') else 'other'
        self.status=status if type(status) is int and 100<=status<=599 else None


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args):raise Stop('GitHub redirected; request stopped')


def check_request(method,path,body):
    need(path.startswith(PREFIX),'Unexpected GitHub repository')
    tail=path[len(PREFIX):]
    evidence=r'release-state/service-evidence/[0-9a-f]{64}\.json'
    record=r'release-state/service-records/[0-9a-f]{64}/(?:transaction\.json|evidence/[0-9a-f]{64}\.json)'
    if method=='GET':
        need(body is None and any(re.fullmatch(pattern,tail) for pattern in (
            r'contents/'+re.escape(STATE)+r'\?ref=(?:cd%2Fstate|[0-9a-f]{40})',
            r'contents/(?:'+evidence+'|'+record+r')\?ref=(?:cd%2Fstate|[0-9a-f]{40})',
            r'contents/(?:artifacts/(?:mcp-)?manifest\.json|tools/github-cd/ci-policy\.json)\?ref=[0-9a-f]{40}',
            r'contents/tools/github-services/(?:api-release|worker-release|mcp-release)/artifacts/manifest\.json\?ref=[0-9a-f]{40}',
            # Same fixed repository, read-only immutable reviewed Sandbox archives.
            r'contents/tools/github-services/sandbox-release-20261210/artifacts/(?:api|payment-reconcile)/manifest\.json\?ref=fd1ad47438ad505aabb49554d0f4060c676c6b4c',
            r'contents/tools/github-services/cohost-release-20261211/artifacts/candidate/manifest\.json\?ref=[0-9a-f]{40}',
            r'contents/release-state/records/[0-9a-f]{64}/manifest\.json\?ref=[0-9a-f]{40}',
            r'git/ref/heads/(?:cd/state|main)',r'git/commits/[0-9a-f]{40}',
            r'git/trees/[0-9a-f]{40}(?:\?recursive=1)?',r'actions/runs/[1-9][0-9]{0,19}',
            r'actions/runs/[1-9][0-9]{0,19}/attempts/1/jobs\?per_page=100')),
            'GitHub read outside fixed scope')
        return
    need(isinstance(body,dict),'Missing GitHub write body')
    if method=='PUT':
        need((tail=='contents/'+STATE or re.fullmatch('contents/'+evidence,tail)) and
             body.get('branch')==BRANCH and 'content' in body and
             set(body)<= {'branch','sha','message','content'},'GitHub content write outside state branch')
        if tail!='contents/'+STATE:need('sha' not in body,'Cannot overwrite evidence')
    elif method=='POST' and tail=='git/trees':
        need(set(body)=={'base_tree','tree'} and isinstance(body['tree'],list),'Unexpected archive tree')
        for item in body['tree']:
            need(set(item)=={'path','mode','type','content'} and item['mode']=='100644' and item['type']=='blob' and
                 (item['path']==STATE or re.fullmatch(record,item['path'])),'Archive path outside fixed record')
    elif method=='POST' and tail=='git/commits':
        need(set(body)=={'tree','parents','message'} and len(body['parents'])==1,'Unexpected archive commit')
    elif method=='PATCH' and tail=='git/refs/heads/'+BRANCH:
        need(set(body)=={'sha','force'} and body['force'] is False and re.fullmatch('[0-9a-f]{40}',body['sha']),
             'Force or alternate ref write forbidden')
    else:raise Stop('GitHub mutation outside fixed state scope')


class GithubAPI:
    def __init__(self,token):
        need(isinstance(token,str) and 10<=len(token)<=1000 and not any(c.isspace() for c in token),'Missing GitHub token')
        self.token=token
    def __call__(self,method,path,body=None):
        check_request(method,path,body)
        resource=('evidence' if '/contents/release-state/service-evidence/' in path else
                  'state' if '/contents/'+STATE in path else 'other')
        payload=canonical(body) if body is not None else None
        need(payload is None or len(payload)<=3000000,'GitHub write too large')
        req=urllib.request.Request('https://api.github.com'+path,method=method,data=payload,headers={
            'Authorization':'Bearer '+self.token,'Accept':'application/vnd.github+json',
            'Content-Type':'application/json','User-Agent':'kinu-service-release'})
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect(),
            urllib.request.HTTPSHandler(context=ssl.create_default_context()))
        try:
            with opener.open(req,timeout=30) as response:
                raw=response.read(4000001)
                need(response.status in (200,201) and len(raw)<=4000000,'Invalid GitHub response')
                return json.loads(raw)
        except urllib.error.HTTPError as exc:
            missing=exc.code==404 and method=='GET' and re.fullmatch(
                re.escape(PREFIX)+r'contents/release-state/service-evidence/[0-9a-f]{64}\.json\?ref=cd%2Fstate',path)
            exc.close()
            if missing:raise MissingEvidence() from None
            raise GithubFailure(method,resource,exc.code) from None
        except (urllib.error.URLError,TimeoutError,OSError):
            raise GithubFailure(method,resource) from None
