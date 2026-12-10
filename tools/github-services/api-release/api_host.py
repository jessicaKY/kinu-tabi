"""Root-only adapter; secrets stay in a root-private overlay on the same host."""
import copy,hashlib,io,json,os,subprocess,tarfile,time
from pathlib import Path
from common import need,digest
from bootstrap_host import protected_file,normalized_configuration
from host_github import read_authority
from database_binding import DatabaseBinding
import api_plan,api_request

class ApiHost:
    def __init__(self,plan,context,reader,directory,*,run=subprocess.run,clock=time.time):
        self.plan,self.context,self.reader,self.directory=plan,context,reader,Path(directory)
        self.run,self.clock=run,clock
    def command(self,args,timeout=30):
        r=self.run(args,capture_output=True,timeout=timeout,env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin',
            'HOME':'/nonexistent','LANG':'C.UTF-8'})
        need(r.returncode==0 and len(r.stdout)<=4000000,'Fixed API host command failed; retain journal')
        return r.stdout
    def inspect(self,role):
        need(role in ('api',*api_plan.ROLES),'Unknown API release role')
        return json.loads(self.command(['docker','inspect','kinu-tabi-test-'+role+'-1']))[0]
    def authority(self):
        state,_=read_authority(self.reader,self.clock)
        api_request.verify(state,self.context,digest(self.context),int(self.clock()))
        self.database_binding=DatabaseBinding(state['published'],protected_file)
    def other_versions(self):
        result={}
        for role in api_plan.ROLES:
            v=self.inspect(role)
            self.database_binding.inspect(role,v)
            need(v['State']['Running'] is True and v['State']['Paused'] is False,'Worker unexpectedly stopped')
            result[role]={'containerId':v['Id'],'imageId':v['Image'],
                'configurationSha256':digest(normalized_configuration(v,role)),
                'startedAt':v['State']['StartedAt'],'restarts':v['RestartCount']}
        return result
    def compose(self):
        args=['docker','compose','--project-name','kinu-tabi-test']
        b=self.plan['baseline']
        for path in b['composeOrder']:
            need(hashlib.sha256(protected_file(path)).hexdigest()==b['composeFiles'][path],'Compose file changed')
            args+=['--file',path]
        return args+['--file',str(self.directory/'api.yaml')]
    def preflight(self,p):
        api_plan.validate(p,int(self.clock()))
        self.authority()
        v=self.inspect('api');b=p['baseline']
        self.database_binding.inspect('api',v)
        self.database_binding.compatible_image('api',p['candidate']['imageId'],p['candidate']['sourceMapSha256'])
        need(v['Id']==b['containerId'] and v['Image']==b['imageId'] and v['State']['Running'] is True and
             v['State']['Paused'] is False and v['State'].get('Health',{}).get('Status')=='healthy' and
             digest(normalized_configuration(v,'api'))==b['configurationSha256'],'API baseline drifted')
        need(v['Config']['Cmd']==api_plan.COMMAND and v['Config'].get('Entrypoint') in (None,[]) and
             v['Config'].get('StopSignal','SIGTERM') in (None,'','SIGTERM','15') and
             v['Path']=='uvicorn' and v['Args']==api_plan.COMMAND[1:],'Unreviewed API process or stop signal')
        need(v['Config']['Labels']['com.docker.compose.project.config_files'].split(',')==b['composeOrder'] and
             self.other_versions()==b['others'],'Service topology changed')
        need(json.loads(self.command(['docker','version','--format','{{json .Server.Version}}']))=='25.0.16',
             'Docker stop semantics require reviewed version')
        version=self.command(['docker','exec',b['containerId'],'python','-c',
            'import uvicorn;print(uvicorn.__version__)']).decode().strip()
        need(version=='0.38.0','Uvicorn shutdown version changed')
        raw=protected_file(api_plan.ROOT+'/artifacts/'+p['archive']['sha256']+'.docker.tar.gz',512000000)
        need(len(raw)==p['archive']['bytes'] and hashlib.sha256(raw).hexdigest()==p['archive']['sha256'],'API archive mismatch')
        im=json.loads(self.command(['docker','image','inspect',p['candidate']['imageId']]))[0]
        need(im['Id']==p['candidate']['imageId'] and im['Architecture']=='arm64' and im['Os']=='linux',
             'API image not preloaded')
        # First release is provenance-only; reject any executable image configuration change.
        previous=json.loads(self.command(['docker','image','inspect',b['imageId']]))[0]
        need(im['Config']==previous['Config'],'Candidate changes runtime image configuration')
        self.original=v
        env=dict(e.split('=',1) for e in v['Config']['Env'])
        need(len(env)==len(v['Config']['Env']),'Duplicate environment keys')
        need(not any(k.startswith('UVICORN_') for k in env) and env.get('WEB_CONCURRENCY','1')=='1',
             'Environment can override reviewed single-process drain behavior')
        self.expected_env=env
        escaped={k:value.replace('$','$$') for k,value in env.items()}
        raw=('services:\n  api:\n    env_file: !reset []\n    environment: !override '+json.dumps(escaped,sort_keys=True)+
             '\n    image: '+json.dumps(p['candidate']['imageId'])+'\n').encode()
        path=self.directory/'api.yaml'
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
        rendered=json.loads(self.command(self.compose()+['config','--format','json']))['services']['api']
        need(rendered['image']==p['candidate']['imageId'] and rendered['environment']==escaped,
             'Rendered API environment changed')
        self.database_binding.rendered('api',rendered,p['candidate']['sourceMapSha256'])
    def stop(self,cid):
        need(cid==self.plan['baseline']['containerId'],'Wrong API stop target')
        # Daemon waits indefinitely; client wait is bounded. No SIGKILL fallback.
        # A timeout leaves this one operation pending and cannot lead to replacement.
        # Recheck the protected database/backup binding immediately before stop.
        self.database_binding.inspect('api',self.inspect('api'))
        self.stop_started=int(self.clock())
        self.command(['docker','stop','--time','-1',cid],180)
    def verify_stopped(self,p):
        v=self.inspect('api');s=v['State']
        need(v['Id']==p['baseline']['containerId'] and v['Image']==p['baseline']['imageId'] and
             s['Running'] is False and s['Status']=='exited' and s['OOMKilled'] is False and s['ExitCode'] in (0,143) and
             v['RestartCount']==self.original['RestartCount'] and
             digest(normalized_configuration(v,'api'))==p['baseline']['configurationSha256'] and
             self.other_versions()==p['baseline']['others'],'API did not finish cleanly; do not replace')
        # Uvicorn 0.38 re-raises SIGTERM after graceful completion (exit 143).
        # Exit code alone cannot prove drain: require this invocation's terminal lifecycle messages.
        logs=self.run(['docker','logs','--since',str(self.stop_started),v['Id']],capture_output=True,timeout=15)
        need(logs.returncode==0 and len(logs.stdout)+len(logs.stderr)<4000000,'Shutdown log unavailable')
        text=(logs.stdout+logs.stderr).decode(errors='replace')
        need('Application shutdown complete.' in text and 'Finished server process [1]' in text and
             'timeout graceful shutdown exceeded' not in text and 'Application shutdown failed' not in text,
             'No complete graceful shutdown evidence')
    def replace(self,p):
        self.verify_stopped(p)
        rendered=json.loads(self.command(self.compose()+['config','--format','json']))['services']['api']
        self.database_binding.rendered('api',rendered,p['candidate']['sourceMapSha256'])
        self.command(self.compose()+['up','--detach','--no-deps','--no-build','--pull','never',
            '--wait','--wait-timeout','90','api'],120)
    def verify_candidate(self,p):
        v=self.inspect('api');b=p['baseline']
        self.database_binding.inspect('api',v,p['candidate']['sourceMapSha256'])
        need(v['Id']!=b['containerId'] and v['Image']==p['candidate']['imageId'] and
             v['State']['Running'] is True and v['State'].get('Health',{}).get('Status')=='healthy' and
             digest(normalized_configuration(v,'api'))==b['configurationSha256'] and
             v['Config']['Labels']['com.docker.compose.project.config_files'].split(',')==
                b['composeOrder']+[str(self.directory/'api.yaml')] and
             dict(e.split('=',1) for e in v['Config']['Env'])==self.expected_env and
             self.other_versions()==b['others'],'API/worker identity changed unexpectedly')
        raw=self.command(['docker','cp',v['Id']+':/usr/local/share/kinu/api-release.json','-'])
        with tarfile.open(fileobj=io.BytesIO(raw),mode='r:*') as tar:
            rows=tar.getmembers();need(len(rows)==1 and rows[0].isfile() and rows[0].size<=16000,'Invalid API marker')
            marker=tar.extractfile(rows[0]).read()
        need(hashlib.sha256(marker).hexdigest()==p['candidate']['markerSha256'],'API marker mismatch')
        metadata=json.loads(marker)
        need(metadata['sourceMapSha256']==p['candidate']['sourceMapSha256'],'API source marker mismatch')
        health=json.loads(self.command(['docker','exec',v['Id'],'python','-c',
            'import urllib.request;print(urllib.request.urlopen("http://127.0.0.1:8000/api/health",timeout=10).read().decode())']))
        data=health.get('data',health)
        need(data.get('status')=='ok' and data.get('database')=='connected' and
             data.get('schemaVersion')=='0019_image_edits','API health/schema failed')
        return {'imageId':v['Image'],'configurationSha256':b['configurationSha256'],'schema':'0019_image_edits',
                'healthy':True,'otherServicesUnchanged':True,'markerSha256':p['candidate']['markerSha256']}
