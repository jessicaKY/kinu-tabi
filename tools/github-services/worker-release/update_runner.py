"""Worker update mode for existing services-cd workflow. No separate publishing endpoint."""
import copy,hashlib,json,time
from pathlib import Path
from common import need,digest,exact,sha
from service_controller import Controller
from update_driver import UpdateDriver
from aws_transport import AwsServiceIO
import update_plan,update_request,preflight_collectors as collectors,live_acceptance,service_identity

HERE=Path(__file__).resolve().parent

def collector_hashes():
    # Bind all new Worker update code into each proof, not just the importing wrapper.
    files=sorted(HERE.glob('*.py'))
    code=digest({p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in files})
    return {k:code for k in ('ci','quota','archives','compatibility','operation','final')}

def archives(api,state,config):
    pins=config['archivePins'];need(len(pins)==2,'Previous and candidate Worker update archives required')
    rows=[]
    for pin in pins:
        exact(pin,'plan commit path manifestSha256 recordSha256')
        matches=[r for r in state.get('serviceImageArchives',[]) if r.get('plan')==pin['plan'] and r.get('commit')==pin['commit']]
        need(len(matches)==1 and digest(matches[0])==pin['recordSha256'],'Worker update archive receipt missing')
        record=matches[0];manifest=collectors.file_json(api,pin['path'],pin['commit'],pin['manifestSha256'])
        need(all(record.get(k) is True and manifest.get(k) is True for k in
             ('restoreLoadVerified','sensitiveLayerReviewPassed')) and record.get('downloadVerified') is True,
             'Worker update archive not reviewed/restored')
        need(manifest['archive']['sha256']==record['sha256'] and manifest['archive']['bytes']==record['bytes'],
             'Worker update archive identity mismatch')
        rows.append(manifest)
    before,after=rows
    p=config['workerPlan']
    need(all(after['archive'][k]==p['archive'][k] for k in ('sha256','bytes')), 'Worker archive mismatch')
    for role,c in p['candidates'].items():
        need(before['services'][role]['imageId']==p['baseline'][role]['imageId'] and
             all(after['services'][role][k]==v for k,v in c.items()),'Worker artifact provenance mismatch')
    return {'candidateSaved':True,'previousSaved':True,'restoreVerified':True,'sensitiveReviewPassed':True}

def installation(state,c):
    expected=c['hostRuntime'];p=state.get('servicePrerequisites',{}).get(expected['plan'],{})
    need(all(p.get(k)==expected[k] for k in ('plan','planSha256','bundleSha256','loaderSha256','runtimeDocument')) and
         p.get('executorEnabled') is True and p.get('servicesUnchanged') is True and
         p.get('privateKeyExported') is False and p.get('imagesLoaded') is True and
         p.get('archiveSha256')==c['workerPlan']['archive']['sha256'] and
         p.get('images')=={r:v['imageId'] for r,v in c['workerPlan']['candidates'].items()}, 'Worker update executor not installed/verified')

def run(env,run,api,store,evidence,config,policy,*,clock=time.time,sleep=time.sleep,make_aws=None,final_collect=None):
    need(config.get('releaseType')=='workers','Wrong Worker update release type')
    now=int(clock());source=run['sourceCommit'];state,revision=store.read();action=env['INPUT_ACTION']
    trusted=collector_hashes()
    if action=='準備整套發布':
        need(state.get('authority')=='github' and state.get('enabled') is True and state.get('macPublisherEnabled') is False and
             state.get('active') is None and not state['published'].get('recoveryRequired'),'Shared publication unavailable')
        ci_id=env.get('INPUT_CI_RUN','');need(ci_id.isdecimal() and int(ci_id)>0,'CI run required')
        p=copy.deepcopy(config['workerPlan']);p.update(sourceCommit=source,createdAt=now,expiresAt=now+3600)
        op=update_plan.operation(p,now)
        facts={'ci':collectors.collect_ci(api,source,int(ci_id),policy),'archives':archives(api,state,config),
               'quota':collectors.collect_quota(run['quota'],json.loads(env.get('INPUT_CAPACITY','{}')),now),
               'compatibility':{'schema':'0019_image_edits','changesDatabase':False,'backwardCompatible':True,'order':[op['id']]}}
        installation(state,config)
        plan={'version':1,'sourceCommit':source,'baselineSha256':digest(state['published']),'createdAt':now,'expiresAt':now+3600,
              'operations':[op],'evidence':{}}
        reservation={'phase':'services-preparing','sourceCommit':source,'publishedSha256':plan['baselineSha256'],
                     'runId':run['id'],'startedAt':now,'configurationSha256':digest(config)}
        state['active']=reservation;store.write(revision,state,'Reserve shared lock for fixed Worker update release')
        plan['evidence']=collectors.seal(evidence,plan,facts,trusted['ci'],now)
        ticket=Controller(store,evidence,None,trusted).prepare(plan,int(clock()),reservation)
        return {'prepared':True,'ticket':ticket,'sourceCommit':source,'expiresAt':plan['expiresAt'],'deployed':False,'service':'workers'}
    a=state.get('active') or {};ticket=env.get('INPUT_TICKET','')
    need(sha(ticket) and a.get('ticket')==ticket and digest(a['plan'])==ticket and a['plan']['sourceCommit']==source,
         'Worker update batch identity changed')
    identities=service_identity.Identities(env,store,clock=clock)
    aws=make_aws(store) if make_aws else AwsServiceIO(identities.aws,store,clock=clock)
    if action=='查核既有批次' and (now>=a['plan']['expiresAt'] or state['published'].get('recoveryRequired')):
        identities.gate();rid=a.get('resultId')
        status=aws.get_ssm(rid)['Status'] if rid else 'requires-reviewed-recovery'
        return {'ticket':ticket,'phase':a['phase'],'resultId':rid,'providerStatus':status,'commandsSent':0,'completed':False}
    p=copy.deepcopy(config['workerPlan']);p.update(sourceCommit=source,createdAt=a['plan']['createdAt'],expiresAt=a['plan']['expiresAt'])
    op=update_plan.operation(p,now)
    need(a['plan']['operations']==[op] and a['publishedBefore']==state['published'] and
         not state['published'].get('recoveryRequired'),'Worker update plan/baseline changed')
    driver=UpdateDriver(p,aws,evidence,source,trusted['operation'])
    driver.context=update_request.context(op,p,ticket,now)
    controller=Controller(store,evidence,driver,trusted)
    if action=='查核既有批次':
        phase=controller.inspect(ticket,now) if a['phase']=='services-sent' else a['phase']
        return {'ticket':ticket,'phase':phase,'commandsSent':0,'completed':False}
    need(action=='執行已核准批次','Unsupported Worker update action')
    approval={'ticket':ticket,'actor':'jessicaKY','confirmed':True,'expiresAt':a['plan']['expiresAt']}
    deadline=min(a['plan']['expiresAt'],now+1200)
    while int(clock())<deadline:
        current,_=store.read();phase=current['active']['phase']
        if phase=='services-prepared':controller.dispatch(ticket,approval,int(clock()))
        elif phase=='services-sent':
            outcome=controller.inspect(ticket,int(clock()))
            if outcome=='pending':sleep(10)
            elif outcome=='failed':raise ValueError('Worker update failed; retain same transaction')
        elif phase=='services-awaiting-completion':
            from shared_store import PREFIX
            need(api('GET',PREFIX+'git/ref/heads/main',None)['object']['sha']==source,'Main moved')
            key,report=(final_collect or live_acceptance.collect)(store,evidence,controller,ticket,config,env,clock)
            revision=controller.complete(ticket,key,int(clock()))
            return {'completed':True,'service':'workers','ticket':ticket,'stateCommit':revision,'finalEvidence':key,
                    'verificationVersion':2,'entries':report['entries'],'humanAcceptanceConfirmed':False}
        else:raise ValueError('Ambiguous Worker update operation; inspect without resending')
    raise ValueError('Bounded wait ended; inspect same Worker update command')
