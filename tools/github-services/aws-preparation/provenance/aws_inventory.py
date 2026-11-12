"""Read-only host metadata. Never export environment values or customer data."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

ROLES = ('api','hold-expiry','payment-reconcile','lifecycle-worker','try-on-worker')
def run(args): return subprocess.check_output(args,text=True,timeout=30)
def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def collect():
    result={'observedAtUTC':datetime.now(timezone.utc).isoformat(),'mutations':False,'services':{},'configFiles':{}}
    for role in ROLES:
        c=json.loads(run(['docker','inspect','kinu-tabi-test-'+role+'-1']))[0]
        im=json.loads(run(['docker','image','inspect',c['Image']]))[0]
        configs=c['Config']['Labels']['com.docker.compose.project.config_files'].split(',')
        for p in configs:
            assert p.startswith('/opt/kinu/') and Path(p).is_file()
            result['configFiles'][p]=sha(p)
        # Env values and docker history are intentionally excluded.
        env_names=sorted(x.split('=',1)[0] for x in im.get('Config',{}).get('Env',[]))
        result['services'][role]={'imageId':c['Image'],'image':c['Config']['Image'],
            'repoDigests':im.get('RepoDigests',[]),'architecture':im['Architecture'],'os':im['Os'],
            'size':im['Size'],'running':c['State']['Running'],'health':c['State'].get('Health',{}).get('Status'),
            'command':c['Config']['Cmd'],'entrypoint':c['Config'].get('Entrypoint'),
            'composeFiles':configs,'imageEnvNames':env_names,
            'layers':im.get('RootFS',{}).get('Layers',[]),
            'mounts':[{'type':m['Type'],'source':m['Source'],'destination':m['Destination'],'rw':m['RW']} for m in c['Mounts']]}
    result['diskFreeBytes']=shutil.disk_usage('/opt/kinu').free
    result['backupProgramSha256']=sha('/opt/kinu/ops/backup-host.py')
    result['backupService']=run(['systemctl','show','kinu-test-backup.service',
        '--property=Result,ExecMainStatus,ExecMainStartTimestamp,ExecMainExitTimestamp']).strip().splitlines()
    result['backupTimer']=run(['systemctl','show','kinu-test-backup.timer',
        '--property=ActiveState,LastTriggerUSec,NextElapseUSecRealtime']).strip().splitlines()
    print('KINU_AWS_PREP_HOST:'+json.dumps(result,sort_keys=True,separators=(',',':')))

if __name__=='__main__':collect()
