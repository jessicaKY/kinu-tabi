"""Offline AWS release preparation. This module never invokes a shell or cloud API."""
import hashlib
import json
import re
import time
import copy

ACCOUNT='478815938270'
REGION='ap-east-2'
INSTANCE='i-0822339ee16c1a738'
ROLES=('api','hold-expiry','payment-reconcile','lifecycle-worker','try-on-worker')
ROOT='/opt/kinu/cd'
SCHEMA='0019_image_edits'

class Stop(ValueError): pass
def need(ok,message):
    if not ok: raise Stop(message)
def canonical(value):return (json.dumps(value,sort_keys=True,separators=(',',':'))+'\n').encode()
def digest(value):return hashlib.sha256(canonical(value)).hexdigest()
def full_sha(value,length=64):return isinstance(value,str) and re.fullmatch('[0-9a-f]{%d}'%length,value) is not None
def image_id(value):return isinstance(value,str) and value.startswith('sha256:') and full_sha(value[7:])

def validate(plan,baseline,now=None):
    now=int(time.time()) if now is None else now
    need(set(plan)=={'version','service','instance','region','createdAt','expiresAt','baselineSha256',
        'candidate','previous','ci','schema','changesDatabase','changesConfig','approval','coordination'},'計畫欄位不符')
    need(plan['version']==1 and plan['instance']==INSTANCE and plan['region']==REGION,'主機範圍不符')
    role=plan['service'];need(role in ROLES,'服務不在核准範圍')
    need(type(plan['createdAt']) is int and type(plan['expiresAt']) is int and
         plan['createdAt']<=now<plan['expiresAt']<=plan['createdAt']+3600,'計畫過期或尚未生效')
    need(plan['baselineSha256']==digest(baseline),'主機查核基準不符')
    need(plan['schema']==SCHEMA and plan['changesDatabase'] is False and plan['changesConfig'] is False,
         '本流程不允許migration、資料還原或設定變更')
    need(set(plan['approval'])=={'actor','deploymentAllowed','rollbackAllowed'} and
         plan['approval']['actor']=='jessicaKY' and plan['approval']['deploymentAllowed'] is True and
         plan['approval']['rollbackAllowed'] is False,'缺少指定部署授權；回復須另開核准批次')
    need(plan['coordination']=='jessicaKY/kinu-tabi:cd/state:release-state/frontend.json','只能使用同一共用鎖')
    for key in ('candidate','previous'):
        item=plan[key]
        need(set(item)=={'imageId','archiveSha256','sourceCommit','sourceMapSha256','architecture',
            'offHostVerified','sensitiveLayerReviewPassed','restoreLoadVerified'},'映像證據欄位不符')
        need(image_id(item['imageId']) and full_sha(item['archiveSha256']) and
             full_sha(item['sourceCommit'],40) and full_sha(item['sourceMapSha256']),'成品或來源識別不符')
        need(item['architecture']=='arm64' and item['offHostVerified'] is True and
             item['sensitiveLayerReviewPassed'] is True and item['restoreLoadVerified'] is True,
             '映像尚未離機保存、敏感層審查或隔離載入驗證')
    observed=baseline['services'][role]
    need(plan['previous']['imageId']==observed['imageId'],'前版不等於現行主機版本')
    need(plan['candidate']['imageId']!=plan['previous']['imageId'],'不能以重啟同版冒充發布驗收')
    ci=plan['ci']
    need(set(ci)=={'sourceCommit','runId','attempt','conclusion','evidenceSha256'} and
         ci['sourceCommit']==plan['candidate']['sourceCommit'] and type(ci['runId']) is int and ci['runId']>0 and
         ci['attempt']==1 and ci['conclusion']=='success' and full_sha(ci['evidenceSha256']),'缺少同版CI證據')
    return role

def compile_plan(plan,baseline,now=None):
    role=validate(plan,baseline,now)
    ticket=digest(plan)
    directory=ROOT+'/transactions/'+ticket
    # Only trusted baseline paths are accepted; the caller cannot provide compose fragments.
    observed=baseline['services'][role]
    files=observed['composeFiles']
    need(files and len(files)==len(set(files)),'設定鏈不完整')
    for path in files:
        need(path.startswith('/opt/kinu/') and '..' not in path.split('/') and
             re.fullmatch(r'/[A-Za-z0-9_./-]+',path) and full_sha(baseline['configFiles'].get(path)), '設定檔範圍不符')
    base=['docker','compose','--project-name','kinu-tabi-test']
    for path in files:base+=['--file',path]
    def command(name):
        return base+['--file',directory+'/'+name+'.json','up','--detach','--no-deps',
                     '--no-build','--pull','never','--wait','--wait-timeout','90',role]
    return {'ticket':ticket,'service':role,'container':'kinu-tabi-test-'+role+'-1',
        'directory':directory,'expectedImage':plan['previous']['imageId'],
        'candidateImage':plan['candidate']['imageId'],
        'configFiles':{p:baseline['configFiles'][p] for p in files},
        'releaseOverride':{'services':{role:{'image':plan['candidate']['imageId']}}},
        'rollbackOverride':{'services':{role:{'image':plan['previous']['imageId']}}},
        'releaseCommand':command('release'),'rollbackCommand':command('rollback'),
        'automaticRollback':False,'databaseRestore':False,'pullOrBuild':False,
        'workerBusinessAcceptance':'Reuse unchanged evidence; running is not business acceptance'}

def assert_host_matches(compiled,current):
    need(current['imageId']==compiled['expectedImage'] and current['running'] is True,'主機版本已變或未運行')
    need(current['configFiles']==compiled['configFiles'],'主機設定雜湊已變')
    need(current['candidateImageId']==compiled['candidateImage'] and current['candidateArchitecture']=='arm64',
         '候選映像尚未正確載入主機')


class Transaction:
    """Testable orchestration over the *same* GitHub Store. Adapter is injected, never auto-discovered."""
    def __init__(self,store,adapter):self.store,self.adapter=store,adapter
    def prepare(self,plan,baseline,now):
        compiled=compile_plan(plan,baseline,now)
        state,rev=self.store.read()
        need(state.get('authority')=='github' and state.get('enabled') is True and
             state.get('macPublisherEnabled') is False and state['active'] is None and
             not state['published'].get('recoveryRequired'),'共用狀態不符或已有發布工作')
        ticket=digest(plan)
        state['active']={'phase':'service-prepared','ticket':ticket,'plan':copy.deepcopy(plan),
            'compiled':compiled,'baseline':copy.deepcopy(baseline),'publishedBefore':copy.deepcopy(state['published'])}
        self.store.write(rev,state,'Prepare fixed AWS service release without deployment')
        return ticket
    def dispatch(self,ticket,now):
        state,rev=self.store.read();active=state['active']
        need(active and active['phase']=='service-prepared' and active['ticket']==ticket,'沒有相符待發布批次')
        need(now<active['plan']['expiresAt'],'核准計畫已過期')
        need(digest(active['plan'])==ticket and
             compile_plan(active['plan'],active['baseline'],now)==active['compiled'], '計畫或基準已變')
        need(state['published']==active['publishedBefore'],'正式狀態已變')
        # Adapter must verify installed executor/document hashes, approved bundle and quota before this point.
        self.adapter.preflight(active)
        active['phase']='service-dispatch-requested'
        self.store.write(rev,state,'Persist one AWS command intent before send; never resend')
        command_id=self.adapter.send(ticket)
        need(isinstance(command_id,str) and re.fullmatch(r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}',command_id),
             '命令回應不明；保留意圖，不重送')
        state,rev=self.store.read()
        need(state['active']['ticket']==ticket and state['active']['phase']=='service-dispatch-requested','發布鎖已變')
        state['active'].update(phase='service-command-sent',commandId=command_id)
        self.store.write(rev,state,'Record AWS command id; inspect only from here')
        return command_id
    def inspect(self,ticket):
        state,rev=self.store.read();a=state['active']
        need(a and a['ticket']==ticket and a['phase']=='service-command-sent','缺少明確命令ID，請協調者核對，不重送')
        result=self.adapter.inspect(a['commandId'])
        if result['status']=='pending':return result
        if result['status']!='success':
            a['phase']='service-recovery-required';a['failure']=result
            state['published']['recoveryRequired']=True
            self.store.write(rev,state,'AWS service command failed; hold lock for explicit recovery')
            return result
        # Do not release on process exit alone. Four entries and source archive must be checked first.
        a['phase']='service-awaiting-acceptance';a['result']=result
        self.store.write(rev,state,'AWS command done; awaiting entry and source preservation evidence')
        return result

    def complete(self,ticket,evidence,now):
        """Adapter must atomically archive evidence AND state via the existing CAS store.

        This is an offline protocol contract, not a deployed GitHub/SSM adapter.
        """
        state,rev=self.store.read();a=state['active']
        need(a and a['ticket']==ticket and a['phase']=='service-awaiting-acceptance','尚未到驗收階段')
        need(state['published']==a['publishedBefore'],'正式紀錄已變')
        need(set(evidence)=={'ticket','commandId','service','imageId','sourceCommit','checkedAt',
             'host','entries','sourceArchive','artifactArchive','unchangedBusinessEvidence'},'驗收欄位不符')
        p=a['plan'];c=a['compiled']
        need(evidence['ticket']==ticket and evidence['commandId']==a['commandId'] and
             evidence['service']==p['service'] and evidence['imageId']==c['candidateImage'] and
             evidence['sourceCommit']==p['candidate']['sourceCommit'],'驗收版本不符')
        need(type(evidence['checkedAt']) is int and p['createdAt']<=evidence['checkedAt']<=now and
             now-evidence['checkedAt']<=3600,'驗收時間不符')
        need(evidence['host']=={'passed':True,'otherServicesUnchanged':True,'configUnchanged':True,
             'schema':SCHEMA},'主機驗收未通過')
        origins=('https://www.jessicakylin.com','https://kinu-tabi.vercel.app',
                 'https://43.213.13.28','http://127.0.0.1:5173')
        need(set(evidence['entries'])==set(origins),'四入口證據不全')
        for origin,item in evidence['entries'].items():
            need(set(item)=={'passed','reportSha256','testedThisRun'} and item['passed'] is True and
                 full_sha(item['reportSha256']) and type(item['testedThisRun']) is bool and
                 (item['testedThisRun'] or origin==origins[-1]),'入口驗收失敗或沿用範圍不符')
        for key in ('sourceArchive','artifactArchive','unchangedBusinessEvidence'):
            need(full_sha(evidence[key]),'缺少封存或未改功能證據hash')
        # Resolve/check artifact contents, not caller-supplied booleans, before complete.
        self.adapter.verify_evidence(a,evidence)
        record={'ticket':ticket,'plan':p,'evidence':evidence,'completedAt':now}
        state.setdefault('services',{})[p['service']]=record
        state.setdefault('serviceHistory',[]).append(record)
        state['active']=None
        # Deliberately do not overwrite frontend sourceCommit or fabricate a frontend release.
        self.store.write_with_evidence(rev,state,record,'Complete accepted AWS service and preserve evidence')
        return record
