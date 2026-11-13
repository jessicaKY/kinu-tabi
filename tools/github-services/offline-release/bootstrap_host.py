"""Fixed Linux adapter for the reviewed one-time worker bootstrap protocol.

Not installed or exposed by a CLI. Activation must verify this module's installed
hash, hold the host mutex, and provide a durable journal before calling stage.
No cloud IAM, arbitrary shell, database writes, image build/pull or auto-retry.
"""
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import tarfile
import time

from common import need,digest,sha
from host_github import HostGitReader,read_authority
from legacy_idle import ROLES
from worker_fence import FileFence
from worker_bootstrap import compile_plan,ROOT

SPY=ROOT+'/bin/py-spy-0.4.3-linux-aarch64'
SPY_SHA='ad6e22882e8dcaced4f0a76fef10d372645cc7b94c48a289ebe1bedb754774ed'


def protected_file(path,limit=256000):
    p=Path(path)
    for value in [p,*p.parents]:
        s=value.lstat()
        need(not stat.S_ISLNK(s.st_mode) and s.st_uid==0 and s.st_mode&0o022==0,'Host file not root protected')
    need(p.is_file() and p.stat().st_size<=limit,'Host file exceeds approved bounds')
    return p.read_bytes()


def normalized_configuration(raw,role):
    """Only the explicit image/fence/Compose bookkeeping differences are omitted."""
    value=copy.deepcopy({'Config':raw['Config'],'HostConfig':raw['HostConfig'],'Mounts':raw['Mounts']})
    c=value['Config'];c.pop('Image',None);c.pop('Hostname',None)
    c['Env']=sorted(e for e in c.get('Env',[]) if e.split('=',1)[0] not in ('KINU_CD_FENCE_DIR','KINU_CD_IMAGE_ID'))
    labels=c.get('Labels') or {}
    for key in ('com.docker.compose.config-hash','com.docker.compose.image','com.docker.compose.project.config_files',
                'com.docker.compose.replace','com.docker.compose.depends_on','org.kinu.cd.worker-overlay'):
        labels.pop(key,None)
    c['Labels']=labels
    directory=ROOT+'/worker-fences/'+role
    def is_fence(m):return m.get('Source')==directory and m.get('Target',m.get('Destination'))=='/run/kinu-cd'
    mounts=value['HostConfig'].get('Mounts') or []
    value['HostConfig']['Mounts']=[m for m in mounts if not is_fence(m)]
    # Bind order is not configuration identity; retain every full source/target
    # and option string so source, destination and read-only changes still fail.
    if isinstance(value['HostConfig'].get('Binds'),list):
        value['HostConfig']['Binds']=sorted(value['HostConfig']['Binds'])
    value['Mounts']=sorted((m for m in value['Mounts'] if not is_fence(m)),key=lambda m:m['Destination'])
    return value


class BootstrapHost:
    def __init__(self,plan,*,run=subprocess.run,reader=None,clock=time.time):
        need(os.geteuid()==0,'Bootstrap host requires protected root execution')
        self.plan=plan;self.compiled=compile_plan(plan,int(clock()));self.clock=clock
        self.run=run;self.reader=reader if reader is not None else HostGitReader()
        self.ticket=self.compiled['ticket'];self.previous={}

    def command(self,args,timeout=30):
        result=self.run(args,capture_output=True,timeout=timeout,env={
            'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','HOME':'/nonexistent','LANG':'C.UTF-8'})
        need(result.returncode==0 and len(result.stdout)<=4000000,'Fixed host command failed; preserve journal')
        return result.stdout

    def inspect(self,role):
        need(role in (*ROLES,'api'),'Unknown role')
        return json.loads(self.command(['docker','inspect','kinu-tabi-test-'+role+'-1']))[0]

    def authority(self,ticket,phase):
        need(ticket==self.ticket,'Wrong bootstrap ticket')
        state,_=read_authority(self.reader,self.clock);active=state.get('active') or {}
        if active.get('phase') in ('services-requested','services-sent'):
            import worker_request
            value=active.get('hostContext') or {}
            worker_request.verify(state,value,digest(value),int(self.clock()))
            need(value['bootstrapPlan']==self.plan and value['kind']==
                 ('bootstrap' if phase=='worker-bootstrap-requested' else 'resume'),'Wrong host operation phase')
            return dict(active,acceptance=value['acceptance'])
        allowed={'worker-bootstrap-requested':('worker-bootstrap-requested','worker-bootstrap-sent'),
                 'worker-bootstrap-accepted':('worker-bootstrap-accepted','worker-bootstrap-resume-sent')}
        need(phase in allowed and active.get('phase') in allowed[phase] and active.get('ticket')==ticket and
             active.get('plan')==self.plan and active['publishedBefore']==state['published'] and
             not state['published'].get('recoveryRequired') and int(self.clock())<self.plan['expiresAt'],
             'Fresh shared bootstrap authority unavailable')
        return active

    def observe_all(self):
        version=json.loads(self.command(['docker','version','--format','{{json .Server.Version}}']))
        need(version=='25.0.16','Frozen termination implementation requires reviewed Docker version')
        result={}
        for role in (*ROLES,'api'):
            v=self.inspect(role);self.previous[role]=v
            paths=v['Config']['Labels']['com.docker.compose.project.config_files'].split(',')
            need(len(paths)==len(set(paths)) and all(p.startswith('/opt/kinu/') for p in paths),'Unexpected compose chain')
            hashes={p:hashlib.sha256(protected_file(p)).hexdigest() for p in paths}
            if role!='api':
                need(v['Config'].get('User','') in ('','0','root'),'Worker fence identity must be reviewed root user')
                need(not any(m['Destination']=='/run/kinu-cd' for m in v['Mounts']),'Worker already has a fence; use normal release')
                need(not any(e.startswith(('KINU_CD_FENCE_DIR=','KINU_CD_IMAGE_ID=')) for e in v['Config']['Env']),
                     'Worker fence environment already present')
            result[role]={'containerId':v['Id'],'imageId':v['Image'],'running':v['State']['Running'],
                'paused':v['State']['Paused'],'configurationSha256':digest(normalized_configuration(v,role)),
                'composeFiles':hashes,'composeOrder':paths}
        return result

    def source(self,role):
        need(role in ROLES,'Unknown worker source')
        cid=self.plan['services'][role]['containerId']
        raw=self.command(['docker','cp',cid+':/app/'+ROLES[role],'-'])
        with tarfile.open(fileobj=io.BytesIO(raw),mode='r:*') as tar:
            rows=tar.getmembers()
            need(len(rows)==1 and rows[0].isfile() and rows[0].size<2000000,'Unexpected source archive')
            return tar.extractfile(rows[0]).read()

    def verify_archive_and_images(self,archive,services):
        path=Path(ROOT+'/artifacts/'+archive['sha256']+'.docker.tar.gz')
        raw=protected_file(path,512000000)
        need(len(raw)==archive['bytes'] and hashlib.sha256(raw).hexdigest()==archive['sha256'],'Candidate archive differs')
        for role,item in services.items():
            v=json.loads(self.command(['docker','image','inspect',item['candidateImage']]))[0]
            need(v['Id']==item['candidateImage'] and v['Architecture']=='arm64' and v['Os']=='linux','Candidate not preloaded')
        need(hashlib.sha256(protected_file(SPY,8000000)).hexdigest()==SPY_SHA,'Unreviewed stack reader')
        # Resolve all private overlays before freezing any process. A shared
        # env_file may have changed since an older worker was first created.
        for role,item in services.items():
            path=self.override_path(role)
            raw=self.override_bytes(role,item,self.compiled['services'][role]['override'])
            fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,'wb') as file:
                file.write(raw);file.flush();os.fsync(file.fileno())
            rendered=json.loads(self.command(self.compose_args(item,path)+['config','--format','json']))
            desired=self.override_data(role,item,self.compiled['services'][role]['override'])['services'][role]
            observed=rendered['services'][role]
            # `compose config` re-escapes dollars for reusable serialized output.
            rendered_env={k:v.replace('$','$$') for k,v in desired['environment'].items()}
            need(observed['image']==desired['image'] and observed.get('environment')==rendered_env,
                 'Compose environment changed; stop before freezing workers')

    def override_path(self,role):
        need(role in self.plan['services'],'Unknown replacement role')
        return Path(ROOT+'/transactions')/self.ticket/(role+'.yaml')

    def override_data(self,role,item,override):
        need(item==self.plan['services'][role] and override==self.compiled['services'][role]['override'],
             'Unapproved override')
        original=self.previous[role]
        need(original['Id']==item['containerId'],'Original environment belongs to another container')
        entries=original['Config']['Env']
        env=dict(e.split('=',1) for e in entries)
        need(len(env)==len(entries) and not any(k.startswith('KINU_CD_') for k in env),
             'Ambiguous original worker environment')
        private=copy.deepcopy(override)
        private['services'][role]['environment']=dict(env,**override['services'][role]['environment'])
        return private

    def override_bytes(self,role,item,override):
        service=self.override_data(role,item,override)['services'][role]
        # !reset prevents newly added env_file keys from leaking into an older
        # worker; !override also removes new explicit Compose environment keys.
        # Escape interpolation so literal dollars in private values survive.
        env={k:v.replace('$','$$') for k,v in service['environment'].items()}
        lines=['services:', '  '+json.dumps(role)+':', '    env_file: !reset []',
               '    environment: !override '+json.dumps(env,sort_keys=True)]
        lines += ['    '+k+': '+json.dumps(v,sort_keys=True) for k,v in service.items() if k!='environment']
        return ('\n'.join(lines)+'\n').encode()

    def compose_args(self,item,path):
        args=['docker','compose','--project-name','kinu-tabi-test']
        for p in item['composeOrder']:
            need(hashlib.sha256(protected_file(p)).hexdigest()==item['composeFiles'][p],'Compose file changed before replacement')
            args+=['--file',p]
        return args+['--file',str(path)]

    def pause(self,cid):
        need(cid in {x['containerId'] for x in self.plan['services'].values()},'Unapproved pause target')
        self.command(['docker','pause',cid])

    def restore_unchanged_originals(self,baseline,attempts,ticket,journal):
        """Undo only our pre-replacement freezes; never restart/replace a process."""
        need(len(attempts)==len(set(attempts)) and set(attempts)<=set(ROLES), 'Unknown pause attempt')
        self.authority(ticket,'worker-bootstrap-requested')
        observations={}
        for role in ROLES:
            v=self.inspect(role);old=self.previous[role];b=baseline[role]
            need(v['Id']==b['containerId']==old['Id'] and v['Image']==b['imageId'] and
                 v['State']['Running'] is True and v['State']['Pid']==old['State']['Pid'] and
                 v['State']['StartedAt']==old['State']['StartedAt'] and v['RestartCount']==old['RestartCount'] and
                 digest(normalized_configuration(v,role))==b['configurationSha256'] and
                 all(hashlib.sha256(protected_file(p)).hexdigest()==h for p,h in b['composeFiles'].items()),
                 'Original process changed; cannot undo freezes automatically')
            need(role in attempts or v['State']['Paused'] is False,'Unexpected original pause')
            observations[role]=v
        for role in reversed(attempts):
            if observations[role]['State']['Paused']:
                self.authority(ticket,'worker-bootstrap-requested')
                journal('restore-original-requested',{'service':role,'containerId':baseline[role]['containerId']})
                self.command(['docker','unpause',baseline[role]['containerId']])
                after=self.inspect(role)
                need(after['Id']==baseline[role]['containerId'] and after['State']['Paused'] is False and
                     after['State']['Running'] is True,'Original unpause not verified; retain shared lock')

    def frozen_observation(self,role):
        v=self.inspect(role);pid=v['State']['Pid'];need(type(pid)is int and pid>1,'Missing worker PID')
        root=Path('/proc')/str(pid)
        raw=(root/'root/app'/ROLES[role]).read_bytes()
        return {'containerId':v['Id'],'imageId':v['Image'],'running':v['State']['Running'],
            'paused':v['State']['Paused'],'pid':pid,'startedAt':v['State']['StartedAt'],'restarts':v['RestartCount'],
            'taskCount':len(list((root/'task').iterdir())),
            'childCount':len((root/'task'/str(pid)/'children').read_text().split()),
            'sourceSha256':hashlib.sha256(raw).hexdigest()}

    def stack(self,pid):
        need(type(pid)is int and pid>1,'Invalid worker PID')
        return json.loads(self.command([SPY,'dump','--json','--nonblocking','--pid',str(pid)],10))

    def readonly_counts(self):
        script="""import json
from sqlalchemy import text
from app.database import get_engine
engine=get_engine()
queries={'schema':'SELECT version_num FROM alembic_version',
'payments':"SELECT COUNT(*) FROM payment_orders WHERE payment_status IN ('PAYMENT_PENDING','REVIEW_REQUIRED','REFUND_REQUIRED')",
'refunds':"SELECT COUNT(*) FROM refunds WHERE status IN ('PROCESSING','REVIEW_REQUIRED')",
'mail':"SELECT COUNT(*) FROM notification_jobs WHERE status IN ('SENDING','REVIEW_REQUIRED')",
'try_on':"SELECT COUNT(*) FROM ai_try_on.jobs WHERE status IN ('PROCESSING','UNKNOWN')"}
with engine.connect() as c:
 with c.begin():
  c.execute(text('SET TRANSACTION READ ONLY'))
  c.execute(text("SET LOCAL statement_timeout='5s'"))
  result={k:c.execute(text(q)).scalar_one() for k,q in queries.items()}
print(json.dumps(result))
"""
        return json.loads(self.command(['docker','exec','kinu-tabi-test-api-1','python','-c',script]))

    def initialize_paused(self,compiled,ticket):
        role=next(r for r,c in self.compiled['services'].items() if c==compiled)
        path=Path(compiled['fenceDirectory'])
        need(path.parent==Path(ROOT+'/worker-fences') and path.parent.is_dir(),'Missing protected fence parent')
        for parent in [path.parent,*path.parent.parents]:
            s=parent.lstat()
            need(stat.S_ISDIR(s.st_mode) and not stat.S_ISLNK(s.st_mode) and
                 s.st_uid==0 and s.st_mode&0o022==0,'Fence parent not root protected')
        path.mkdir(mode=0o700)
        FileFence(path,role,compiled['imageId']).initialize(ticket)

    def kill_frozen(self,cid):
        need(cid in {x['containerId'] for x in self.plan['services'].values()},'Unapproved termination target')
        v=json.loads(self.command(['docker','inspect',cid]))[0]
        need(v['State']['Running'] is True and v['State']['Paused'] is True,'Container no longer frozen')
        self.authority(self.ticket,'worker-bootstrap-requested')
        self.command(['docker','kill','--signal','KILL',cid],20)

    def verify_stopped(self,cid):
        v=json.loads(self.command(['docker','inspect',cid]))[0]
        need(v['State']['Running'] is False and v['State']['Pid']==0,'Original worker not stopped')

    def replace(self,role,item,override):
        path=self.override_path(role)
        need(protected_file(path)==self.override_bytes(role,item,override),'Private environment overlay changed')
        args=self.compose_args(item,path)+['up','--detach','--no-deps','--no-build','--pull','never',role]
        self.authority(self.ticket,'worker-bootstrap-requested');self.command(args,45)

    def verify_paused_replacement(self,role,item,compiled,ticket):
        v=self.inspect(role);env=dict(x.split('=',1) for x in v['Config']['Env'])
        self.verify_image_label(v,item['candidateImage'])
        mounts=[m for m in v['Mounts'] if m['Destination']=='/run/kinu-cd']
        chain=v['Config']['Labels']['com.docker.compose.project.config_files'].split(',')
        need(chain==item['composeOrder']+[ROOT+'/transactions/'+ticket+'/'+role+'.yaml'] and
             all(hashlib.sha256(protected_file(p)).hexdigest()==h for p,h in item['composeFiles'].items()),
             'Replacement compose chain changed')
        need(v['Image']==item['candidateImage'] and v['State']['Running'] is True and v['RestartCount']==0 and
             env.get('KINU_CD_FENCE_DIR')=='/run/kinu-cd' and env.get('KINU_CD_IMAGE_ID')==item['candidateImage'] and
             len(mounts)==1 and mounts[0]['Source']==compiled['fenceDirectory'] and mounts[0]['RW'] is True and
             digest(normalized_configuration(v,role))==item['configurationSha256'],'Replacement changed unapproved configuration')
        state=FileFence(compiled['fenceDirectory'],role,item['candidateImage']).snapshot(ticket)
        return {'imageId':v['Image'],'pausedClaims':state['paused'],'activeWork':state['activeWork'],
            'uncertainWork':state['uncertainWork'],'configurationVerified':True}

    def verify_image_label(self,container,image):
        value=json.loads(self.command(['docker','image','inspect',image]))[0]
        label=(value['Config'].get('Labels') or {}).get('org.kinu.cd.worker-overlay')
        sha(label)
        need(value['Id']==image and container['Image']==image and
             (container['Config'].get('Labels') or {}).get('org.kinu.cd.worker-overlay')==label,
             'Replacement image bookkeeping label differs from pinned image')

    def verify_api_unchanged(self,baseline):
        v=self.inspect('api')
        need(v['Id']==baseline['api']['containerId'] and v['Image']==baseline['api']['imageId'] and
             v['State']['Running'] is True and v['State'].get('Health',{}).get('Status')=='healthy','API changed or unhealthy')

    def verify_cloud_acceptance(self,ticket,report_hash):
        active=self.authority(ticket,'worker-bootstrap-accepted')
        need(active.get('acceptance',{}).get('reportSha256')==report_hash and
             active['acceptance'].get('passed') is True,'Cloud acceptance missing')

    def resume_fence(self,role,image,ticket,report_hash):
        need(role in ROLES and image==self.plan['services'][role]['candidateImage'],'Wrong resume identity')
        self.verify_paused_replacement(role,self.plan['services'][role],self.compiled['services'][role],ticket)
        def verify(t,r,i,h):
            self.verify_cloud_acceptance(t,h)
            return True
        FileFence(ROOT+'/worker-fences/'+role,role,image).resume(ticket,report_hash,verify)

    def verify_resumed(self,role,image,ticket):
        v=self.inspect(role);fence=FileFence(ROOT+'/worker-fences/'+role,role,image)
        with fence.locked():state=fence.read()
        need(state['ticket']==ticket and v['Image']==image,'Resume identity changed')
        return {'imageId':image,'running':v['State']['Running'],'pausedClaims':state['paused'],'uncertainWork':len(state['uncertain'])}
