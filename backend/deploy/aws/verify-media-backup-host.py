"""Read-only verification of the published media backup; downloads stay on the private host."""
import json,subprocess,hashlib,tarfile,urllib.request,urllib.error
from pathlib import Path
root=Path('/opt/kinu/releases/KT-20261023-media-publication')
out=root/'post-verify';out.mkdir(exist_ok=False)
bucket='kinu-tabi-test-artifacts-gbimmvhmq9yy'
def run(args):
 return subprocess.check_output(args,text=True)
def aws(*args):
 return run(['aws',*args,'--region','ap-east-2'])
manifest_path=max(Path('/opt/kinu/runtime/backups').glob('kinu-test-*.manifest.json'),key=lambda p:p.stat().st_mtime)
downloaded_manifest=out/manifest_path.name
aws('s3','cp','s3://'+bucket+'/backups/'+manifest_path.name,str(downloaded_manifest),'--only-show-errors')
assert manifest_path.read_bytes()==downloaded_manifest.read_bytes()
manifest=json.loads(downloaded_manifest.read_text())
assert manifest['database']=='kinu_test' and manifest['latestDeletionJournalsRequired'] is True
evidence={'manifest':manifest_path.name,'privateMediaFiles':manifest['privateMediaFiles'],'files':{},'sourceDatabaseOverwritten':False}
for name,details in manifest['files'].items():
 assert Path(name).name==name and name.startswith('kinu-test-')
 key='backups/'+name
 aws('s3','cp','s3://'+bucket+'/'+key,str(out/name),'--only-show-errors')
 digest=hashlib.sha256((out/name).read_bytes()).hexdigest()
 assert digest==details['sha256'] and (out/name).stat().st_size==details['bytes']
 head=json.loads(aws('s3api','head-object','--bucket',bucket,'--key',key))
 assert head['ServerSideEncryption']=='AES256' and 'ExpireBackups' in head.get('Expiration','')
 evidence['files'][name]={'sha256':digest,'bytes':details['bytes'],'encryption':'AES256','expiryRuleVerified':True}
 if name.endswith('.media.tar.gz'):
  with tarfile.open(out/name,'r:gz') as media:
   entries=media.getmembers()
   assert len(entries)==manifest['privateMediaFiles']
   assert all(p.name.startswith('media/') and '..' not in Path(p.name).parts and p.isfile() and not p.issym() and not p.islnk() for p in entries)
  try:urllib.request.urlopen('https://'+bucket+'.s3.ap-east-2.amazonaws.com/'+key,timeout=20)
  except urllib.error.HTTPError as error:assert error.code==403
  else:raise AssertionError('Private media backup accessible anonymously')
  evidence['anonymousMediaBackupAccessDenied']=True
 if name.endswith('.dump'):
  toc=run(['docker','run','--rm','--volume',str(out)+':/backup:ro','postgres:16-bookworm','pg_restore','--list','/backup/'+name])
  assert 'TABLE DATA' in toc
  evidence['postgresDumpReadable']=True
container=json.loads(run(['docker','inspect','kinu-tabi-test-api-1']))[0]
assert container['Config']['Image']=='kinu-tabi-release:KT-20261023-media-retention-v1'
check=run(['docker','exec','kinu-tabi-test-api-1','python','-c',"import hashlib,json;from pathlib import Path;print(json.dumps({n:hashlib.sha256((Path('/app/app')/n).read_bytes()).hexdigest() for n in ['retention.py','try_on.py']}))"])
assert json.loads(check)=={'retention.py':'8b0a90eff729fd29af4d1d4de339abfd6762f6cf86d0f3daf870701537fd91c2','try_on.py':'50ec5e1217996a10f08a70592c6bccb0560839d24cae5f2aa45c84a8ea2b9566'}
assert hashlib.sha256(Path('/opt/kinu/ops/backup-host.py').read_bytes()).hexdigest()=='75f830f5e0e2189d4479faf26b12d3b820685be36c3f650aef698767e81368da'
assert run(['systemctl','is-enabled','kinu-test-backup.timer']).strip()=='enabled'
assert run(['systemctl','is-active','kinu-test-backup.timer']).strip()=='active'
assert run(['systemctl','show','kinu-test-backup.service','--property=Result','--value']).strip()=='success'
evidence.update(passed=True,publishedCodeHashesVerified=True,dailyBackupTimerEnabled=True,dailyBackupTimerActive=True,backupServiceResult='success')
(root/'post-verification.json').write_text(json.dumps(evidence,indent=2))
print(json.dumps(evidence))
