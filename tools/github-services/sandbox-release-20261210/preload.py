"""Fixed admin image preload under the shared lock; no service/runtime changes."""
import fcntl, hashlib, json, os, stat, subprocess, sys
from pathlib import Path
ROOT=Path('/opt/kinu/cd');INPUT=ROOT/'preparations/KT-SANDBOX-PRELOAD-20261210'
def raw(v):return (json.dumps(v,sort_keys=True,separators=(',',':'))+'\n').encode()
def sha(v):return hashlib.sha256(v).hexdigest()
def protected(p,limit=256000):
 for q in [p,*p.parents]:
  s=q.lstat();assert s.st_uid==0 and not stat.S_ISLNK(s.st_mode) and not s.st_mode&0o022,'Unprotected input'
 s=p.stat();assert stat.S_ISREG(s.st_mode) and s.st_size<=limit
 return p.read_bytes()
def call(args):return subprocess.check_output(args,timeout=240)
def save(p,v):
 with p.open('xb') as f:f.write(raw(v));f.flush();os.fsync(f.fileno())
def main():
 assert os.geteuid()==0;os.umask(0o077);sys.dont_write_bytecode=True
 p=json.loads(protected(INPUT/'plan.json'));plan_sha=sha(raw(p))
 assert p['plan']=='KT-SANDBOX-PRELOAD-20261210' and p['servicesMayRestart'] is False and p['iamChanges'] is False
 assert set(p['images'])=={'api','payment-reconcile'}
 prior=json.loads(protected(ROOT/'executor-activation.json'));assert prior==p['runtime']
 assert sha(protected(ROOT/'host_executor.py'))==prior['loaderSha256']
 sys.path.insert(0,str(ROOT/'executors'/prior['bundleSha256']))
 from host_github import HostGitReader,read_authority
 from bootstrap_host import normalized_configuration
 reader=HostGitReader()
 def authority():
  state,_=read_authority(reader);a=state.get('active') or {}
  assert state['authority']=='github' and state['enabled'] and state['macPublisherEnabled'] is False
  assert not state['published']['recoveryRequired'] and a.get('phase')=='admin-preload-prepared'
  assert a.get('planSha256')==plan_sha and a.get('publishedBefore')==state['published']
 def baseline():
  for role,b in p['baseline'].items():
   v=json.loads(call(['docker','inspect','kinu-tabi-test-'+role+'-1']))[0]
   paths=v['Config']['Labels']['com.docker.compose.project.config_files'].split(',')
   assert v['Id']==b['containerId'] and v['Image']==b['imageId'] and v['State']['Running'] and not v['State']['Paused']
   assert v['State']['StartedAt']==b['startedAt'] and v['RestartCount']==b['restarts']
   assert paths==b['composeOrder'] and sha(raw(normalized_configuration(v,role)))==b['configurationSha256']
   assert all(sha(protected(Path(f)))==h for f,h in b['composeFiles'].items())
   if role=='api':assert v['State'].get('Health',{}).get('Status')=='healthy'
 lockfd=os.open(ROOT/'host.lock',os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW,0o600)
 with os.fdopen(lockfd,'w') as host_lock:
  fcntl.flock(host_lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  authority();baseline();assert not (INPUT/'result.json').exists()
  transport=protected(INPUT/'lfs_transport.py');assert sha(transport)==p['lfsTransportSha256']
  scope={'__name__':'reviewed_lfs_transport'};exec(compile(transport,'lfs_transport.py','exec'),scope)
  disk=os.statvfs(ROOT);assert disk.f_bavail*disk.f_frsize>sum(v['archive']['bytes'] for v in p['images'].values())*3+1000000000
  receipts={}
  for role,c in p['images'].items():
   authority();a=c['archive'];archive=ROOT/'artifacts'/(a['sha256']+'.docker.tar.gz')
   if not archive.exists():scope['LFS'](scope['host_download_headers'](),base=scope['SSH_BASE']).download(a['sha256'],a['bytes'],archive)
   content=protected(archive,512000000);assert len(content)==a['bytes'] and sha(content)==a['sha256'];del content
   save(INPUT/(role+'-load-intent.json'),{'imageId':c['imageId'],'archiveSha256':a['sha256']})
   call(['docker','image','load','--input',str(archive)])
   new=json.loads(call(['docker','image','inspect',c['imageId']]))[0]
   old=json.loads(call(['docker','image','inspect',p['baseline'][role]['imageId']]))[0]
   assert new['Id']==c['imageId'] and new['Architecture']=='arm64' and new['Os']=='linux' and new['Config']==old['Config']
   baseline();authority()
   receipt={'plan':'KT-SANDBOX-'+role.upper()+'-PRELOAD-20261210','planSha256':plan_sha,
    'bundleSha256':prior['bundleSha256'],'loaderSha256':prior['loaderSha256'],'runtimeDocument':p['runtimeDocument'],
    'archiveSha256':a['sha256'],'images':{role:c['imageId']},'imagesLoaded':True,'executorEnabled':True,
    'servicesUnchanged':True,'privateKeyExported':False,'deployed':False}
   receipts[role]=receipt;save(INPUT/(role+'-result.json'),receipt)
  assert json.loads(protected(ROOT/'executor-activation.json'))==prior
  baseline();authority();save(INPUT/'result.json',receipts);print(json.dumps(receipts,sort_keys=True))
if __name__=='__main__':main()
