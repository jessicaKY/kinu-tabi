"""One-repository Git LFS transport, bounded bytes and immutable SHA-256 identity.

Credentials and signed URLs are memory-only. No redirects, proxy, retry, delete,
arbitrary repositories, token creation, or implicit default Git authentication.
Callers own the shared publication lock and persist intent before upload.
"""
import base64
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import urllib.parse

from common import need, sha, Stop

# HTTPS Basic and SSH RemoteAuth use distinct canonical endpoints.
BASE = 'https://github.com/jessicaKY/kinu-tabi.git/info/lfs'
SSH_BASE = 'https://lfs.github.com/jessicaKY/kinu-tabi'
BATCH = BASE + '/objects/batch'
MEDIA = 'application/vnd.git-lfs+json'
MAX_BYTES = 512_000_000
STORAGE_HOSTS = frozenset({'github-cloud.s3.amazonaws.com', 'github-cloud.s3.us-east-1.amazonaws.com',
                           'github-cloud.s3.us-east-2.amazonaws.com', 'github-cloud.s3-external-1.amazonaws.com',
                           'objects.githubusercontent.com', 'github-cloud.githubusercontent.com'})


def valid_url(url, api=False):
    u = urllib.parse.urlsplit(url)
    need(u.scheme == 'https' and u.port in (None, 443) and not u.username and not u.password and
         not u.fragment and '\\' not in url and not any(c.isspace() for c in url), 'LFS URL invalid')
    if api:
        need(any(url.startswith(base+'/') for base in (BASE,SSH_BASE)) and not u.query,
             'LFS API outside fixed repository')
    else:
        need(u.hostname in STORAGE_HOSTS, 'Unreviewed LFS storage origin')
    return u


def request(url, method, headers, *, payload=None, output=None, expected_size=None, expected_hash=None, api=False):
    """Exact status handling with bounded response. Error text never includes URL/token."""
    u = valid_url(url, api)
    need(all(isinstance(k,str) and isinstance(v,str) and '\r' not in k+v and '\n' not in k+v
             for k,v in headers.items()), 'Invalid LFS headers')
    need(not {'host','cookie','proxy-authorization','transfer-encoding'} & {k.lower() for k in headers},
         'Unapproved LFS header')
    connection = http.client.HTTPSConnection(u.hostname, u.port or 443, timeout=60, context=ssl.create_default_context())
    try:
        path = u.path + ('?'+u.query if u.query else '')
        connection.request(method,path,body=payload,headers=dict({'User-Agent':'kinu-cd-lfs/1'},**headers))
        response = connection.getresponse()
        need(response.status in ((200,201,202,204) if method=='PUT' else (200,)),
             'LFS request status '+str(response.status)+'; inspect existing operation before a write')
        if output is None:
            raw = response.read(64001)
            need(len(raw)<=64000,'LFS metadata exceeds limit')
            return raw
        need(type(expected_size) is int and 0<expected_size<=MAX_BYTES and sha(expected_hash),'Missing download identity')
        declared = response.getheader('Content-Length')
        need(declared is None or declared == str(expected_size),'LFS download size changed')
        h=hashlib.sha256(); size=0
        with Path(output).open('xb') as file:
            while True:
                chunk=response.read(min(1024*1024,expected_size-size+1))
                if not chunk:break
                size+=len(chunk);need(size<=expected_size,'LFS download exceeds approved size')
                h.update(chunk);file.write(chunk)
            file.flush();os.fsync(file.fileno())
        need(size==expected_size and h.hexdigest()==expected_hash,'LFS downloaded content mismatch; partial file retained')
        return {'sha256':h.hexdigest(),'bytes':size,'downloadVerified':True}
    except (OSError,http.client.HTTPException):
        raise Stop('LFS transport failed; inspect prior intent before retrying') from None
    finally:
        connection.close()


def token_headers(token):
    need(isinstance(token,str) and re.fullmatch(r'[A-Za-z0-9_]{10,512}',token),'Invalid GitHub token')
    return {'Authorization':'Basic '+base64.b64encode(('x-access-token:'+token).encode()).decode()}


def host_download_headers(run=subprocess.run):
    from host_github import protected_ssh_files, KEY_PATH, KNOWN_HOSTS
    protected_ssh_files()
    result=run(['/usr/bin/ssh','-F','/dev/null','-i',str(KEY_PATH),'-o','IdentitiesOnly=yes',
                '-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','GlobalKnownHostsFile=/dev/null',
                '-o','UserKnownHostsFile='+str(KNOWN_HOSTS),'-o','ForwardAgent=no','-o','ConnectTimeout=10',
                'git@github.com','git-lfs-authenticate jessicaKY/kinu-tabi.git download'],
               capture_output=True,timeout=30,env={'PATH':'/usr/bin:/bin','HOME':'/nonexistent','LANG':'C.UTF-8'})
    need(result.returncode==0 and len(result.stdout)<16000,'Host LFS read authentication failed')
    value=json.loads(result.stdout)
    need(value.get('href')==SSH_BASE and set(value.get('header',{}))=={'Authorization','Github-Deploy-Key'},
         'LFS authentication scope changed')
    return value['header']


class LFS:
    def __init__(self, headers, send=request, *, base=BASE):
        need(base in (BASE,SSH_BASE),'Unapproved repository endpoint')
        need(set(headers)==({'Authorization','Github-Deploy-Key'} if base==SSH_BASE else {'Authorization'}),
             'Explicit single-repository authentication required')
        self.headers=dict(headers);self.send=send;self.base=base

    def batch(self, operation, oid, size):
        need(operation in ('download','upload') and sha(oid) and type(size) is int and 0<size<=MAX_BYTES,
             'LFS operation or object identity invalid')
        body={'operation':operation,'transfers':['basic'],'objects':[{'oid':oid,'size':size}],'hash_algo':'sha256'}
        value=json.loads(self.send(self.base+'/objects/batch','POST',dict(self.headers,Accept=MEDIA,**{'Content-Type':MEDIA}),
                                   payload=json.dumps(body).encode(),api=True))
        need(value.get('transfer','basic')=='basic' and value.get('hash_algo','sha256')=='sha256' and
             len(value.get('objects',[]))==1,'LFS transfer mode changed')
        obj=value['objects'][0]
        need(obj.get('oid')==oid and obj.get('size')==size and 'error' not in obj,'LFS object unavailable or mismatched')
        actions=obj.get('actions',{})
        need(set(actions)<=({'download'} if operation=='download' else {'upload','verify'}),'Unexpected LFS action')
        return actions

    def download(self, oid, size, destination):
        actions=self.batch('download',oid,size)
        need('download'in actions,'Missing LFS download action')
        a=actions['download'];valid_url(a['href'])
        # Only action-specific headers. Never forward the repository token.
        return self.send(a['href'],'GET',a.get('header',{}),output=destination,
                         expected_size=size,expected_hash=oid)

    def upload(self, path, expected_hash, expected_size, journal):
        path=Path(path)
        need(not path.is_symlink() and path.is_file() and path.stat().st_size==expected_size and
             0<expected_size<=MAX_BYTES and sha(expected_hash),'Invalid upload file')
        with path.open('rb') as file:
            need(hashlib.file_digest(file,'sha256').hexdigest()==expected_hash,'Upload file changed')
        journal({'phase':'lfs-upload-requested','sha256':expected_hash,'bytes':expected_size})
        actions=self.batch('upload',expected_hash,expected_size)
        if 'upload'in actions:
            a=actions['upload'];valid_url(a['href'])
            headers=dict(a.get('header',{}));headers['Content-Length']=str(expected_size)
            headers.setdefault('Content-Type','application/octet-stream')
            with path.open('rb') as file:
                self.send(a['href'],'PUT',headers,payload=file)
            journal({'phase':'lfs-payload-acknowledged','sha256':expected_hash,'bytes':expected_size})
        if 'verify'in actions:
            a=actions['verify'];valid_url(a['href'],api=True)
            verify_headers=dict(a.get('header',{}))
            if a['href'].startswith(self.base+'/'):
                verify_headers=dict(self.headers,**verify_headers)
            else:
                need('Authorization'in verify_headers,'Missing action-specific verification authentication')
            journal({'phase':'lfs-verify-requested','sha256':expected_hash,'bytes':expected_size})
            self.send(a['href'],'POST',dict(verify_headers,Accept=MEDIA,**{'Content-Type':MEDIA}),
                      payload=json.dumps({'oid':expected_hash,'size':expected_size}).encode(),api=True)
        journal({'phase':'lfs-upload-acknowledged','sha256':expected_hash,'bytes':expected_size})
        return {'sha256':expected_hash,'bytes':expected_size,'uploadAcknowledged':True,
                'independentDownloadRequired':True}


def pointer(oid,size):
    need(sha(oid) and type(size)is int and 0<size<=MAX_BYTES,'Invalid pointer')
    return f'version https://git-lfs.github.com/spec/v1\noid sha256:{oid}\nsize {size}\n'
