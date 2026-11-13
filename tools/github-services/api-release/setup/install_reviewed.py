"""Reviewed one-time API capability installation; never stops or starts a service.
Run only after API-CD-INSTALL-01 approval and a matching shared GitHub preparation lock.
Input directory is fixed and must be root-owned; no arbitrary caller file paths.
"""
import fcntl,hashlib,json,os,stat,sys,subprocess,tempfile
from pathlib import Path
ROOT=Path('/opt/kinu/cd');INPUT=ROOT/'preparations/API-CD-INSTALL-01'

def need(ok,message):
 if not ok:raise ValueError(message)
def digest(raw):return hashlib.sha256(raw).hexdigest()
def canonical(v):return (json.dumps(v,sort_keys=True,separators=(',',':'))+'\n').encode()
def protected(p,limit=256000):
 for q in [p,*p.parents]:
  s=q.lstat();need(not stat.S_ISLNK(s.st_mode) and s.st_uid==0 and s.st_mode&0o022==0,'Unprotected installation input')
 s=p.stat();need(stat.S_ISREG(s.st_mode) and s.st_size<=limit,'Invalid installation input size')
 return p.read_bytes()
def command(args):
 r=subprocess.run(args,capture_output=True,timeout=180)
 need(r.returncode==0 and len(r.stdout)<4000000,'Fixed install command failed; retain shared lock')
 return r.stdout
def atomic(path,data):
 fd,tmp=tempfile.mkstemp(prefix='.api-install-',dir=path.parent)
 with os.fdopen(fd,'wb') as f:os.fchmod(f.fileno(),0o600);f.write(data);f.flush();os.fsync(f.fileno())
 os.replace(tmp,path)
 d=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
 try:os.fsync(d)
 finally:os.close(d)
def install():
 need(os.geteuid()==0,'Root installation required');os.umask(0o077)
 raw=protected(INPUT/'plan.json');p=json.loads(raw);plan_sha=digest(raw)
 need(p['plan']=='API-CD-INSTALL-01' and p['instance']=='i-0822339ee16c1a738' and
      p['servicesMayRestart'] is False and p['iamChanges'] is False and p['paidResources'] is False,'Installation scope changed')
 previous=json.loads(protected(ROOT/'executor-activation.json'))
 need(previous==p['previousRuntime'] and digest(protected(ROOT/'host_executor.py'))==previous['loaderSha256'],
      'Existing executor changed')
 sys.path.insert(0,str(ROOT/'executors'/previous['bundleSha256']))
 from host_github import HostGitReader,read_authority
 from bootstrap_host import normalized_configuration
 reader=HostGitReader()
 def authority():
  state,_=read_authority(reader);a=state.get('active') or {}
  need(state.get('authority')=='github' and state.get('enabled') is True and state.get('macPublisherEnabled') is False and
       not state['published'].get('recoveryRequired') and a.get('phase')=='api-install-prepared' and
       a.get('planSha256')==plan_sha and a.get('publishedBefore')==state['published'], 'API installation lacks shared lock')
  return state
 def inspect(role):return json.loads(command(['docker','inspect','kinu-tabi-test-'+role+'-1']))[0]
 def check_baseline():
  b=p['baseline'];v=inspect('api');paths=v['Config']['Labels']['com.docker.compose.project.config_files'].split(',')
  need(v['Id']==b['containerId'] and v['Image']==b['imageId'] and v['State']['Running'] is True and
       v['State'].get('Health',{}).get('Status')=='healthy' and paths==b['composeOrder'] and
       digest(canonical(normalized_configuration(v,'api')))==b['configurationSha256'] and
       all(digest(protected(Path(f)))==h for f,h in b['composeFiles'].items()),'API baseline changed')
  for role,expected in b['others'].items():
   v=inspect(role)
   observed={'containerId':v['Id'],'imageId':v['Image'],'configurationSha256':digest(canonical(normalized_configuration(v,role))),
             'startedAt':v['State']['StartedAt'],'restarts':v['RestartCount']}
   need(observed==expected and v['State']['Running'] is True and not v['State']['Paused'],'Worker baseline changed')
 authority();check_baseline()
 manifest_raw=protected(INPUT/'manifest.json');need(digest(manifest_raw)==p['bundleSha256'],'Bundle manifest changed')
 manifest=json.loads(manifest_raw);need(manifest['entrypoint']=='service_executor','Invalid dispatcher')
 sources={name:protected(INPUT/(name+'.py')) for name in manifest['modules']}
 for name,data in sources.items():
  need(digest(data)==manifest['modules'][name],'Module changed');compile(data,name+'.py','exec')
 loader=protected(INPUT/'host_executor.py');need(digest(loader)==p['loaderSha256'],'Loader changed')
 archive=ROOT/'artifacts'/(p['archiveSha256']+'.docker.tar.gz');data=protected(archive,512000000)
 need(len(data)==p['archiveBytes'] and digest(data)==p['archiveSha256'],'Archive changed')
 disk=os.statvfs(ROOT);need(disk.f_bavail*disk.f_frsize>p['archiveBytes']*3+1000000000,'Insufficient staging space')
 destination=ROOT/'executors'/p['bundleSha256'];need(not destination.exists(),'Installation already attempted; inspect instead')
 authority();destination.mkdir(mode=0o700)
 for name,data in sources.items():atomic(destination/(name+'.py'),data)
 atomic(destination/'manifest.json',manifest_raw)
 atomic(destination/'previous-loader.py',protected(ROOT/'host_executor.py'))
 atomic(destination/'previous-activation.json',canonical(previous))
 atomic(destination/'installation-plan.json',raw)
 command(['docker','image','load','--input',str(archive)])
 image=json.loads(command(['docker','image','inspect',p['candidateImage']]))[0]
 old=json.loads(command(['docker','image','inspect',p['baseline']['imageId']]))[0]
 need(image['Id']==p['candidateImage'] and image['Architecture']=='arm64' and image['Os']=='linux' and
      image['Config']==old['Config'],'Loaded API artifact mismatch')
 check_baseline();authority()
 atomic(ROOT/'host_executor.py',loader)
 activation={'version':1,'enabled':True,'bundleSha256':p['bundleSha256'],'loaderSha256':p['loaderSha256']}
 atomic(ROOT/'executor-activation.json',canonical(activation))
 need(json.loads(protected(ROOT/'executor-activation.json'))==activation and
      digest(protected(ROOT/'host_executor.py'))==p['loaderSha256'],'Installed runtime readback failed')
 check_baseline()
 result={'plan':p['plan'],'planSha256':plan_sha,'bundleSha256':p['bundleSha256'],'loaderSha256':p['loaderSha256'],
  'archiveSha256':p['archiveSha256'],'images':{'api':p['candidateImage']},'imagesLoaded':True,'executorEnabled':True,
  'servicesUnchanged':True,'privateKeyExported':False,'apiPublished':False}
 atomic(destination/'installation-result.json',canonical(result));print(json.dumps(result))
def main():
 need(os.geteuid()==0,'Root installation required')
 fd=os.open(ROOT/'host.lock',os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW,0o600)
 with os.fdopen(fd,'w') as lock:
  fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  return install()
if __name__=='__main__':main()
