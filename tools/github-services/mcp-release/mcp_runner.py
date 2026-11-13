"""Independent MCP stage/probe/promote on the same service workflow and lock."""
import copy,hashlib,json,time
from pathlib import Path
from common import need,digest,exact,sha
from service_controller import Controller
from provider_adapter import ProviderDriver
from runtime_io import ServiceIO
from google_transport import GoogleServiceIO
from shared_store import PREFIX
import mcp_plan,release_context,preflight_collectors as collectors,live_acceptance,service_identity
HERE=Path(__file__).resolve().parent

def collector_hashes():
    offline=HERE.parent/'offline-release'
    files=[HERE/'mcp_runner.py',*[offline/n for n in ['mcp_plan.py','provider_adapter.py','google_transport.py','live_acceptance.py','preflight_collectors.py']]]
    code=digest({str(p.relative_to(HERE.parent)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files})
    return {k:code for k in ('ci','quota','archives','compatibility','operation','final')}

def archives(api,state,config):
    pins=config['archivePins'];need(isinstance(pins,list) and 1<=len(pins)<=2,'MCP archive pins required')
    images=set()
    for pin in pins:
        exact(pin,'plan commit path manifestSha256 recordSha256')
        rows=[r for r in state.get('serviceImageArchives',[]) if r.get('plan')==pin['plan'] and r.get('commit')==pin['commit']]
        need(len(rows)==1 and digest(rows[0])==pin['recordSha256'],'MCP preservation receipt missing')
        r=rows[0];m=collectors.file_json(api,pin['path'],pin['commit'],pin['manifestSha256'])
        need(r['sensitiveReviewPassed'] is True and r['isolatedLoadVerified'] is True and
             m['sensitiveReviewPassed'] is True and m['isolatedLoadVerified'] is True and
             m['objects']==r['objects'] and len(r['downloads'])==len(r['objects']) and
             all(d['downloadVerified'] is True for d in r['downloads']),'MCP archive not reviewed/restored')
        images.update(mcp_plan.IMAGE_PREFIX+o['manifestDigest'].removeprefix('sha256:') for o in m['objects'])
    need({config['mcp']['image'],config['mcp']['baseline']['image']}<=images,'MCP images absent from archive')
    return {'candidateSaved':True,'previousSaved':True,'restoreVerified':True,'sensitiveReviewPassed':True}

def create(source,now,baseline,config,proofs):
    m=config['mcp'];need(m['image']!=m['baseline']['image'],'Independent MCP release requires a distinct immutable artifact')
    p={'version':1,'sourceCommit':source,'image':m['image'],'baselineSha256':m['baseline']['snapshotSha256'],
       'createdAt':now,'expiresAt':now+3600,'ciEvidence':proofs['ci'],'archiveEvidence':proofs['archives'],
       'restoreEvidence':proofs['archives'],'compatibilityEvidence':proofs['compatibility'],'quotaEvidence':proofs['quota']}
    c=release_context.mcp_summary(p,m['baseline'])
    ops=[{'id':'mcp-'+kind,'service':'mcp','kind':kind,'candidate':{'image':c['candidateImage'],'revision':c['candidateRevision']},
          'previous':{'image':m['baseline']['image'],'revision':c['previousRevision']},'configurationSha256':c['protectedSha256']}
         for kind in ('stage','promote')]
    ctx={o['id']:{'intentSha256':digest(o),'plan':p,'compiled':c} for o in ops}
    return {'version':1,'sourceCommit':source,'baselineSha256':baseline,'createdAt':now,'expiresAt':now+3600,
            'operations':ops,'evidence':{}},ctx

def run(env,run,api,store,evidence,config,policy,*,clock=time.time,sleep=time.sleep,make_google=None,final_collect=None):
    need(config.get('releaseType')=='mcp','Wrong standalone MCP release type')
    now=int(clock());source=run['sourceCommit'];state,revision=store.read();action=env['INPUT_ACTION'];trusted=collector_hashes()
    if action=='準備整套發布':
        need(state.get('authority')=='github' and state.get('enabled') is True and state.get('macPublisherEnabled') is False and
             state.get('active') is None and not state['published'].get('recoveryRequired'),'Shared publication unavailable')
        ci_id=env.get('INPUT_CI_RUN','');need(ci_id.isdecimal() and int(ci_id)>0,'CI run required')
        facts={'ci':collectors.collect_ci(api,source,int(ci_id),policy),'archives':archives(api,state,config),
            'quota':collectors.collect_quota(run['quota'],json.loads(env.get('INPUT_CAPACITY','{}')),now),
            'compatibility':{'schema':'0019_image_edits','changesDatabase':False,'backwardCompatible':True,'order':['mcp-stage','mcp-promote']}}
        plan,_=create(source,now,digest(state['published']),config,{k:digest(v) for k,v in facts.items()})
        reservation={'phase':'services-preparing','sourceCommit':source,'publishedSha256':plan['baselineSha256'],
                     'runId':run['id'],'startedAt':now,'configurationSha256':digest(config)}
        state['active']=reservation;store.write(revision,state,'Reserve shared lock for independent MCP release')
        plan['evidence']=collectors.seal(evidence,plan,facts,trusted['ci'],now)
        ticket=Controller(store,evidence,None,trusted).prepare(plan,int(clock()),reservation)
        return {'prepared':True,'ticket':ticket,'sourceCommit':source,'expiresAt':plan['expiresAt'],'deployed':False,'service':'mcp'}
    a=state.get('active') or {};ticket=env.get('INPUT_TICKET','')
    need(sha(ticket) and a.get('ticket')==ticket and digest(a['plan'])==ticket and a['plan']['sourceCommit']==source,
         'MCP batch identity changed')
    identities=service_identity.Identities(env,store,clock=clock)
    google=make_google(store) if make_google else GoogleServiceIO(identities.google,store,clock=clock)
    if action=='查核既有批次' and (now>=a['plan']['expiresAt'] or state['published'].get('recoveryRequired')):
        identities.gate();rid=a.get('resultId');r=google.get_mcp_operation(rid) if rid else {}
        return {'ticket':ticket,'phase':a['phase'],'resultId':rid,'commandsSent':0,'completed':False,
                'providerStatus':'failed' if 'error' in r else ('success' if r.get('done') else 'pending-or-recovery')}
    facts={k:evidence.get(v)['facts'] for k,v in a['plan']['evidence'].items()}
    facts['archives']=dict(facts['archives']);facts['archives'].pop('subject')
    p,contexts=create(source,a['plan']['createdAt'],a['plan']['baselineSha256'],config,{k:digest(v) for k,v in facts.items()})
    p['evidence']=a['plan']['evidence']
    need(p==a['plan'] and a['publishedBefore']==state['published'] and not state['published'].get('recoveryRequired'),
         'MCP prepared context or baseline changed')
    io=ServiceIO(google,None,store,evidence,trusted['operation'])
    controller=Controller(store,evidence,ProviderDriver(contexts,io,evidence,source,trusted['operation']),trusted)
    if action=='查核既有批次':
        phase=controller.inspect(ticket,now) if a['phase']=='services-sent' else a['phase']
        return {'ticket':ticket,'phase':phase,'commandsSent':0,'completed':False}
    need(action=='執行已核准批次','Unsupported MCP action')
    approval={'ticket':ticket,'actor':'jessicaKY','confirmed':True,'expiresAt':a['plan']['expiresAt']}
    deadline=min(a['plan']['expiresAt'],now+1200)
    while int(clock())<deadline:
        current,_=store.read();phase=current['active']['phase']
        if phase in ('services-prepared','services-next'):
            if phase=='services-prepared':
                need(digest(io.observe_mcp())==config['mcp']['baseline']['snapshotSha256'],'MCP baseline drifted')
                io.verify_registry_image(config['mcp']['image'])
            controller.dispatch(ticket,approval,int(clock()))
        elif phase=='services-sent':
            outcome=controller.inspect(ticket,int(clock()))
            if outcome=='pending':sleep(10)
            elif outcome=='failed':raise ValueError('MCP operation failed; retain transaction')
        elif phase=='services-awaiting-completion':
            need(api('GET',PREFIX+'git/ref/heads/main',None)['object']['sha']==source,'Main moved')
            key,report=(final_collect or live_acceptance.collect)(store,evidence,controller,ticket,config,env,clock)
            revision=controller.complete(ticket,key,int(clock()))
            return {'completed':True,'service':'mcp','ticket':ticket,'stateCommit':revision,'finalEvidence':key,
                    'verificationVersion':2,'entries':report['entries'],'humanAcceptanceConfirmed':False}
        else:raise ValueError('Ambiguous MCP operation; inspect without resending')
    raise ValueError('Bounded wait ended; inspect existing MCP operation')
