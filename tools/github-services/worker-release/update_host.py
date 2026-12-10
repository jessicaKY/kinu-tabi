"""Root-private worker updates using existing durable fences, not process freezing."""
import hashlib,io,json,os,tarfile,time
from pathlib import Path
from common import need,digest
from api_host import ApiHost
from database_binding import DatabaseBinding
from bootstrap_host import BootstrapHost,protected_file,normalized_configuration
from worker_fence import FileFence
from host_github import read_authority
from legacy_idle import ROLES
import update_plan,update_request

SANDBOX_PENDING_CHECK = r"""
import hashlib,json,time
from datetime import datetime,timezone

def fingerprint(order):
    identity={'orderNo':order['order_no'],'holdId':order['hold_id']}
    return hashlib.sha256((json.dumps(identity,sort_keys=True,separators=(',',':'))+'\n').encode()).hexdigest()

def verify_pending(order,hold,bookings,refunds,records,history,allowance,now):
    from app.financial_records import matches,capture_state,capture_amount
    assert set(allowance)=={'version','orderHoldSha256'} and type(allowance['version']) is int and allowance['version']==1
    assert fingerprint(order)==allowance['orderHoldSha256']
    assert order['payment_environment']=='sandbox' and order['payment_status']=='PAYMENT_PENDING'
    assert hold['id']==order['hold_id'] and hold['status']=='PAYMENT_PENDING'
    assert isinstance(order['created_at'],datetime) and order['created_at'].tzinfo is not None
    assert isinstance(hold['expires_at'],datetime) and hold['expires_at'].tzinfo is not None
    assert now-order['created_at'].timestamp()>=1200 and hold['expires_at'].timestamp()<now
    assert order['capture_status']=='UNKNOWN' and order['captured_amount'] is None
    assert type(bookings) is int and bookings==0 and type(refunds) is int and refunds==0
    assert isinstance(records,list) and len(records)==1
    row=records[0]
    assert matches(order,row) and type(row.get('record_status')) is int and row['record_status']==4
    assert row.get('is_captured') is False and capture_state(row)=='UNKNOWN' and capture_amount(order,row) is None
    embedded=row.get('trade_history',[])
    assert isinstance(embedded,list) and all(isinstance(x,dict) and type(x.get('action')) is int and x['action']==4 for x in embedded)
    assert isinstance(history,dict) and type(history.get('status')) is int and history['status']==0
    assert history.get('rec_trade_id')==row['rec_trade_id'] and history.get('currency') in ('901',901,'TWD')
    actions=history.get('trade_history')
    assert isinstance(actions,list) and actions
    assert all(isinstance(x,dict) and type(x.get('action')) is int and x['action']==4 and
               x.get('success') is True and type(x.get('is_pending')) is bool for x in actions)
    return fingerprint(order)

def run(allowance):
    from sqlalchemy import text
    from app.database import get_engine
    from app.tappay import TapPay
    class ReadOnlyTapPay(TapPay):
        def post(self,path,body):
            assert path in ('/transaction/query','/transaction/trade-history')
            return super().post(path,body)
        def for_order(self,order):
            assert order['payment_environment']==self.environment=='sandbox'
            return super().for_order(order)
    engine=get_engine()
    def snapshot():
        with engine.connect() as c:
            c.execute(text('SET TRANSACTION READ ONLY'))
            c.execute(text("SET LOCAL statement_timeout='5s'"))
            rows=[dict(x) for x in c.execute(text("SELECT * FROM payment_orders WHERE payment_status IN ('PAYMENT_PENDING','REVIEW_REQUIRED','REFUND_REQUIRED') ORDER BY order_no LIMIT 2")).mappings()]
            assert len(rows)==1
            order=rows[0]
            assert fingerprint(order)==allowance['orderHoldSha256'] and order['payment_environment']=='sandbox'
            hold=dict(c.execute(text('SELECT id,status,expires_at FROM resource_holds WHERE id=:h'),{'h':order['hold_id']}).mappings().one())
            bookings=c.execute(text('SELECT count(*) FROM bookings WHERE order_no=:o'),{'o':order['order_no']}).scalar_one()
            refunds=c.execute(text('SELECT count(*) FROM refunds WHERE order_no=:o'),{'o':order['order_no']}).scalar_one()
            c.rollback()
            return order,hold,bookings,refunds
    try:
        before=snapshot();order=before[0]
        provider=ReadOnlyTapPay('sandbox');records=provider.records(order)
        assert len(records)==1
        history=provider.for_order(order).post('/transaction/trade-history',{'rec_trade_id':records[0]['rec_trade_id']})
        matched=verify_pending(*before,records,history,allowance,time.time())
        assert snapshot()==before
        print(json.dumps({'version':1,'orderHoldSha256':matched,'pendingCount':1,
            'providerPendingOnly':True,'snapshotUnchanged':True,'checkedAt':int(time.time())}))
    finally:engine.dispose()
"""

class UpdateHost(ApiHost):
    def authority(self):
        state,_=read_authority(self.reader,self.clock)
        update_request.verify(state,self.context,digest(self.context),int(self.clock()))
        self.database_binding=DatabaseBinding(state['published'],protected_file)
    @property
    def ticket(self):return digest(self.context)
    def fence(self,role,new=False):
        image=self.plan['candidates'][role]['imageId'] if new else self.plan['baseline'][role]['imageId']
        return FileFence(update_plan.ROOT+'/worker-fences/'+role,role,image)
    def files(self,role):
        b=self.plan['baseline'][role]
        for path,h in b['composeFiles'].items():
            need(hashlib.sha256(protected_file(path)).hexdigest()==h,'Worker compose file changed')
    def compose(self,role):
        self.files(role)
        args=['docker','compose','--project-name','kinu-tabi-test']
        for path in self.plan['baseline'][role]['composeOrder']:args+=['--file',path]
        return args+['--file',str(self.directory/(role+'.yaml'))]
    def observed(self,role):
        v=self.inspect(role)
        self.database_binding.inspect(role,v)
        need(v['State']['Running'] is True and v['State']['Paused'] is False,'Service not running')
        if role=='api':need(v['State'].get('Health',{}).get('Status')=='healthy','API unhealthy')
        self.files(role)
        return {'containerId':v['Id'],'imageId':v['Image'],
            'configurationSha256':digest(normalized_configuration(v,role)),
            'composeFiles':self.plan['baseline'][role]['composeFiles'],
            'composeOrder':v['Config']['Labels']['com.docker.compose.project.config_files'].split(','),
            'startedAt':v['State']['StartedAt'],'restarts':v['RestartCount']}
    def read_file(self,cid,path):
        raw=self.command(['docker','cp',cid+':'+path,'-'])
        with tarfile.open(fileobj=io.BytesIO(raw),mode='r:*') as tar:
            rows=tar.getmembers();need(len(rows)==1 and rows[0].isfile() and rows[0].size<=2000000,'Invalid worker source file')
            return tar.extractfile(rows[0]).read()
    def fence_mount(self,v,role,image):
        env=dict(e.split('=',1) for e in v['Config']['Env'])
        mounts=[m for m in v['Mounts'] if m['Destination']=='/run/kinu-cd']
        need(len(env)==len(v['Config']['Env']) and env.get('KINU_CD_FENCE_DIR')=='/run/kinu-cd' and
             env.get('KINU_CD_IMAGE_ID')==image and len(mounts)==1 and
             mounts[0]['Source']==update_plan.ROOT+'/worker-fences/'+role and mounts[0]['RW'] is True,
             'Worker fence environment or mount changed')
        return env
    def preflight(self,p):
        update_plan.validate(p,int(self.clock()));self.original={};self.envs={};self.overlay_hash={};self.new_ids={}
        self.authority()
        need({r:self.observed(r) for r in p['baseline']}==p['baseline'],'Service baseline changed')
        raw=protected_file(update_plan.ROOT+'/artifacts/'+p['archive']['sha256']+'.docker.tar.gz',512000000)
        need(len(raw)==p['archive']['bytes'] and hashlib.sha256(raw).hexdigest()==p['archive']['sha256'],'Worker archive changed')
        for role,c in p['candidates'].items():
            b=p['baseline'][role];v=self.inspect(role);self.original[role]=v
            self.database_binding.compatible_image(role,c['imageId'],c['sourceMapSha256'])
            env=self.fence_mount(v,role,b['imageId'])
            for path,h in [('/app/'+ROLES[role],c['previousSourceSha256']),('/app/app/cd_worker_fence.py',c['fenceSha256'])]:
                need(hashlib.sha256(self.read_file(v['Id'],path)).hexdigest()==h,'Running worker source/fence changed')
            fence=self.fence(role)
            with fence.locked():s=fence.read()
            need(s['paused'] is False and not s['uncertain'],'Existing worker requires recovery')
            candidate=json.loads(self.command(['docker','image','inspect',c['imageId']]))[0]
            previous=json.loads(self.command(['docker','image','inspect',b['imageId']]))[0]
            need(candidate['Id']==c['imageId'] and candidate['Architecture']=='arm64' and candidate['Os']=='linux' and
                 candidate['Config']==previous['Config'],'Worker image executable configuration changed')
            env=dict(env,KINU_CD_IMAGE_ID=c['imageId']);self.envs[role]=env
            escaped={k:value.replace('$','$$') for k,value in env.items()}
            overlay=('services:\n  '+role+':\n    env_file: !reset []\n    environment: !override '+json.dumps(escaped,sort_keys=True)+
                '\n    image: '+json.dumps(c['imageId'])+'\n').encode()
            fd=os.open(self.directory/(role+'.yaml'),os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,'wb') as f:f.write(overlay);f.flush();os.fsync(f.fileno())
            self.overlay_hash[role]=hashlib.sha256(overlay).hexdigest()
            rendered=json.loads(self.command(self.compose(role)+['config','--format','json']))['services'][role]
            need(rendered['image']==c['imageId'] and rendered['environment']==escaped,'Rendered worker config changed')
            self.database_binding.rendered(role,rendered,c['sourceMapSha256'])
        self.api_health()
    def freeze(self,role):self.fence(role).freeze(self.ticket)
    def external_idle(self):
        counts=BootstrapHost.readonly_counts(self)
        expected={'schema':'0019_image_edits','payments':0,'refunds':0,'mail':0,'try_on':0}
        if counts==expected:return
        allowance=self.plan.get('sandboxPendingAllowance')
        need(allowance is not None and set(self.plan['candidates'])=={'payment-reconcile'} and
             counts==dict(expected,payments=1),'External work unresolved; retain paused fences')
        script=SANDBOX_PENDING_CHECK+'\nrun('+repr(allowance)+')\n'
        proof=json.loads(self.command(['docker','exec','kinu-tabi-test-api-1','python','-B','-c',script],90))
        from common import exact,fresh
        exact(proof,'version orderHoldSha256 pendingCount providerPendingOnly snapshotUnchanged checkedAt')
        fresh(proof['checkedAt'],int(self.clock()),15)
        need(type(proof['version']) is int and proof['version']==1 and type(proof['pendingCount']) is int and
             proof['pendingCount']==1 and proof['orderHoldSha256']==allowance['orderHoldSha256'] and
             proof['providerPendingOnly'] is True and proof['snapshotUnchanged'] is True,
             'Exact pending Sandbox provider proof did not pass')
    def drain(self):
        end=min(self.clock()+180,self.plan['expiresAt'])
        while self.clock()<end:
            snapshots=[self.fence(r).snapshot(self.ticket) for r in self.plan['candidates']]
            need(all(s['uncertainWork']==0 for s in snapshots),'Uncertain work needs reviewed recovery')
            if all(s['activeWork']==0 for s in snapshots):
                self.external_idle()
                for role in self.plan['candidates']:self.verify_drained(role)
                return
            time.sleep(2)
        raise ValueError('Active work did not drain; no forced termination or retry')
    def verify_drained(self,role):
        need(self.observed(role)==self.plan['baseline'][role],'Draining worker identity changed')
        s=self.fence(role).snapshot(self.ticket)
        need(s['activeWork']==0 and s['uncertainWork']==0,'Worker not drained')
        if self.plan.get('sandboxPendingAllowance') is not None:self.external_idle()
    def stop(self,role):
        self.verify_drained(role)
        # The fixed Python workers are PID 1 and have no SIGTERM handler.
        # Python handles SIGINT; fences are drained before requesting shutdown.
        # Infinite Docker grace time forbids escalation to SIGKILL.
        self.command(['docker','stop','--signal','SIGINT','--time','-1',self.plan['baseline'][role]['containerId']],30)
    def verify_stopped(self,role):
        v=self.inspect(role);b=self.plan['baseline'][role];s=v['State']
        need(v['Id']==b['containerId'] and v['Image']==b['imageId'] and not s['Running'] and
             s['Status']=='exited' and not s['OOMKilled'] and s['ExitCode'] in (0,130) and
             v['RestartCount']==b['restarts'] and digest(normalized_configuration(v,role))==b['configurationSha256'],
             'Worker did not stop cleanly')
        snap=self.fence(role).snapshot(self.ticket)
        need(snap['activeWork']==0 and snap['uncertainWork']==0,'Stopped worker has unresolved work')
    def switch(self,role):
        self.verify_stopped(role)
        self.fence(role).switch_image(self.ticket,self.plan['candidates'][role]['imageId'],digest(self.plan),
            lambda t,r,i,h:t==self.ticket and r==role and i==self.plan['candidates'][role]['imageId'] and h==digest(self.plan))
    def replace(self,role):
        need(hashlib.sha256(protected_file(self.directory/(role+'.yaml'))).hexdigest()==self.overlay_hash[role],
             'Private worker overlay changed')
        rendered=json.loads(self.command(self.compose(role)+['config','--format','json']))['services'][role]
        self.database_binding.rendered(role,rendered,self.plan['candidates'][role]['sourceMapSha256'])
        self.command(self.compose(role)+['up','--detach','--no-deps','--no-build','--pull','never',role],90)
    def verify_candidate(self,role):
        v=self.inspect(role);b=self.plan['baseline'][role];c=self.plan['candidates'][role]
        self.database_binding.inspect(role,v,c['sourceMapSha256'])
        env=self.fence_mount(v,role,c['imageId'])
        self.files(role)
        need(v['Id']!=b['containerId'] and v['Image']==c['imageId'] and v['State']['Running'] is True and
             v['State']['Paused'] is False and v['RestartCount']==0 and env==self.envs[role] and
             digest(normalized_configuration(v,role))==b['configurationSha256'] and
             v['Config']['Labels']['com.docker.compose.project.config_files'].split(',')==
                 b['composeOrder']+[str(self.directory/(role+'.yaml'))],'Candidate worker configuration changed')
        need(role not in self.new_ids or self.new_ids[role]==v['Id'],'Candidate worker changed')
        self.new_ids[role]=v['Id']
        for path,h in [('/app/'+ROLES[role],c['sourceSha256']),('/app/app/cd_worker_fence.py',c['fenceSha256']),
                       ('/usr/local/share/kinu/worker-release.json',c['markerSha256'])]:
            raw=self.read_file(v['Id'],path)
            need(hashlib.sha256(raw).hexdigest()==h,'Candidate source/fence/marker mismatch')
            if path.endswith('worker-release.json'):
                marker=json.loads(raw);need(marker['service']==role and marker['sourceMapSha256']==c['sourceMapSha256'],
                                            'Worker marker provenance mismatch')
        snap=self.fence(role,True).snapshot(self.ticket)
        need(snap['activeWork']==0 and snap['uncertainWork']==0,'Candidate ran before acceptance')
    def api_health(self):
        h=json.loads(self.command(['docker','exec','kinu-tabi-test-api-1','python','-c',
            'import urllib.request;print(urllib.request.urlopen("http://127.0.0.1:8000/api/health",timeout=10).read().decode())']))
        data=h.get('data',h)
        need(data.get('status')=='ok' and data.get('database')=='connected' and data.get('schemaVersion')=='0019_image_edits',
             'API health/schema failed')
    def verify_unchanged(self):
        for role,b in self.plan['baseline'].items():
            if role not in self.plan['candidates']:need(self.observed(role)==b,'Unselected service changed')
        self.api_health()
    def acceptance(self):
        for role in self.plan['candidates']:self.verify_candidate(role)
        self.verify_unchanged()
        proof={'requestTicket':self.ticket,'candidateImages':{r:c['imageId'] for r,c in self.plan['candidates'].items()},
                'configurationSha256':digest(self.plan['baseline']),'pausedCandidatesVerified':True,'apiHealthy':True}
        self.acceptance_hash=digest(proof)
        return proof
    def resume(self,role,proof):
        self.fence(role,True).resume(self.ticket,proof,lambda t,r,i,h:
            t==self.ticket and r==role and i==self.plan['candidates'][role]['imageId'] and h==self.acceptance_hash)
    def verify_resumed(self):
        for role,c in self.plan['candidates'].items():
            v=self.inspect(role);fence=self.fence(role,True)
            with fence.locked():s=fence.read()
            need(v['Id']==self.new_ids[role] and v['Image']==c['imageId'] and v['State']['Running'] is True and
                 not v['State']['Paused'] and v['RestartCount']==0 and s['ticket']==self.ticket and
                 s['paused'] is False and not s['uncertain'],'Worker intake did not resume safely')
        self.verify_unchanged();return update_plan.expected(self.plan)
