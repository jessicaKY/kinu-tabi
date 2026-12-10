"""Manual main-only service runner. Writes use one persistent GitHub transaction."""
import hashlib
import json
import os
from pathlib import Path
import sys
import time
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE/'offline-release'))
sys.path.insert(0,str(HERE/'api-release'))
sys.path.insert(0,str(HERE/'worker-release'))
sys.path.insert(0,str(HERE/'cohost-release'))
sys.path.insert(0,str(HERE/'mcp-release'))
sys.path.insert(0,str(HERE.parent/'github-cd'))
from common import need,digest,sha
from github_transport import GithubAPI
from shared_store import SharedStore,PREFIX
from remote_evidence import RemoteEvidenceStore
from service_controller import Controller,PREFLIGHT
from provider_adapter import ProviderDriver
from runtime_io import ServiceIO
from google_transport import GoogleServiceIO
from aws_transport import AwsServiceIO
from evidence_store import canonical
import service_identity
import preflight_collectors as collectors
import release_context
import live_acceptance
import github_ci
import release_errors


def collector_hashes():
    names={'ci':'preflight_collectors.py','quota':'preflight_collectors.py','archives':'preflight_collectors.py',
           'compatibility':'preflight_collectors.py','operation':'provider_adapter.py','final':'live_acceptance.py'}
    return {k:hashlib.sha256((HERE/'offline-release'/name).read_bytes()).hexdigest() for k,name in names.items()}


def contexts_for(active,evidence,config,now):
    facts={k:evidence.get(v)['facts'] for k,v in active['plan']['evidence'].items()}
    facts['archives']=dict(facts['archives']);facts['archives'].pop('subject')
    rebuilt,contexts=release_context.create(active['plan']['sourceCommit'],active['plan']['createdAt'],
        active['plan']['baselineSha256'],config['workers'],config['mcp'],{k:digest(v) for k,v in facts.items()})
    rebuilt['evidence']=active['plan']['evidence']
    need(rebuilt==active['plan'],'Prepared batch differs from this reviewed source package')
    release_context.check(contexts,rebuilt,now)
    return contexts


def run(env,*,clock=time.time,sleep=time.sleep,api=None,config=None,policy=None,make_io=None,final_collect=None):
    if env.get('INPUT_CONFIRM')!='true':
        raise release_errors.ConfirmationRequired()
    now=int(clock());run=service_identity.context(env,now);source=run['sourceCommit']
    api=api or GithubAPI(env['GH_TOKEN']);store=SharedStore(api);evidence=RemoteEvidenceStore(api)
    config=config or json.loads((HERE/'release-config.json').read_text())
    policy=policy or github_ci.load_policy(HERE.parent/'github-cd'/'ci-policy.json')
    need(api('GET',PREFIX+'git/ref/heads/main',None)['object']['sha']==source,'Main moved; use exact reviewed source')
    if config.get('releaseType')=='selectable':
        need(set(config)=={'releaseType','releases'} and set(config['releases']) in
             ({'workers','mcp'},{'workers','mcp','cohost'}),'Unexpected service profiles')
        if env['INPUT_ACTION']=='準備整套發布':
            target=env.get('INPUT_TARGET','workers')
        else:
            current,_=store.read();active=current.get('active') or {}
            ops=active.get('plan',{}).get('operations',[])
            need(ops and active.get('ticket')==env.get('INPUT_TICKET'),'No existing service ticket')
            target=('cohost' if len(ops)==1 and ops[0]['service']=='database-cohost' else
                    'mcp' if all(o['service']=='mcp' for o in ops) else 'workers')
        need(target in config['releases'],'Unknown release target')
        config=config['releases'][target]
        need(config.get('releaseType')==target and config.get('frontendSource')=='published-before','Profile mode mismatch')
    if config.get('releaseType')=='cohost':
        import cohost_runner
        return cohost_runner.run(env,run,api,store,evidence,config,policy,clock=clock,sleep=sleep)
    if config.get('releaseType')=='mcp':
        import mcp_runner
        return mcp_runner.run(env,run,api,store,evidence,config,policy,clock=clock,sleep=sleep)
    if config.get('releaseType')=='workers':
        if env['INPUT_ACTION']=='查核既有批次':
            current,_=store.read()
            if current.get('adminWorkerReceiptRecovery',{}).get('controllerSource')==source:
                import receipt_recovery
                return receipt_recovery.run(env,run,api,store,evidence,config,policy,clock)
        import update_runner
        return update_runner.run(env,run,api,store,evidence,config,policy,clock=clock,sleep=sleep)
    if config.get('releaseType')=='api':
        import api_runner
        return api_runner.run(env,run,api,store,evidence,config,policy,clock=clock,sleep=sleep)
    trusted=collector_hashes();state,rev=store.read();action=env['INPUT_ACTION']
    if action=='準備整套發布':
        need(state.get('authority')=='github' and state.get('enabled') is True and state.get('macPublisherEnabled') is False and
             state['active'] is None and not state['published'].get('recoveryRequired'),'Shared publication unavailable')
        ci_id=env.get('INPUT_CI_RUN','');need(ci_id.isdecimal() and int(ci_id)>0,'Successful independent CI run required')
        ci=collectors.collect_ci(api,source,int(ci_id),policy)
        archives=collectors.collect_archives(api,state,config)
        collectors.collect_installation(state,config)
        quota=collectors.collect_quota(run['quota'],json.loads(env.get('INPUT_CAPACITY','{}')),now)
        # Only the reviewed fence wrappers and COPY-only MCP packaging are included.
        # No schema migration or product behavior change is authorized by this runner.
        need(config['compatibility']=={'schema':'0019_image_edits','changesDatabase':False,
            'backwardCompatible':True,'order':['workers-bootstrap','mcp-stage','mcp-promote','workers-resume']},
            'Release compatibility scope changed')
        facts={'ci':ci,'archives':archives,'quota':quota,'compatibility':config['compatibility']}
        plan,contexts=release_context.create(source,now,digest(state['published']),config['workers'],config['mcp'],
                                             {k:digest(v) for k,v in facts.items()})
        release_context.check(contexts,plan,now)
        reservation={'phase':'services-preparing','sourceCommit':source,'publishedSha256':plan['baselineSha256'],
                     'runId':run['id'],'startedAt':now,'configurationSha256':digest(config)}
        state['active']=reservation;store.write(rev,state,'Reserve shared lock before preserving service preflight proofs')
        plan['evidence']=collectors.seal(evidence,plan,facts,trusted['ci'],now)
        ticket=Controller(store,evidence,None,trusted).prepare(plan,int(clock()),reservation)
        return {'prepared':True,'ticket':ticket,'sourceCommit':source,'expiresAt':plan['expiresAt'],'deployed':False}
    ticket=env.get('INPUT_TICKET','');need(sha(ticket),'Existing batch ticket required')
    a=state.get('active') or {}
    need(a.get('ticket')==ticket and a['plan']['sourceCommit']==source and digest(a['plan'])==ticket,
         'Existing batch identity changed')
    identities=service_identity.Identities(env,store,clock=clock)
    if action=='查核既有批次' and (now>=a['plan']['expiresAt'] or state['published'].get('recoveryRequired')):
        # Even an expired or failed operation remains inspectable. This path never
        # dispatches, advances state, clears a lock or resumes a worker.
        identities.gate()
        result_id=a.get('resultId');status='requires-reviewed-recovery'
        if result_id:
            if a['operation']['service']=='mcp':
                observed=GoogleServiceIO(identities.google,store,clock=clock).get_mcp_operation(result_id)
                status='failed' if observed.get('error') else ('success' if observed.get('done') else 'pending')
            else:
                observed=AwsServiceIO(identities.aws,store,clock=clock).get_ssm(result_id)
                status=observed['Status']
        return {'ticket':ticket,'phase':a['phase'],'providerStatus':status,'resultId':result_id,
                'commandsSent':0,'stateChanged':False,'completed':False}
    need(a['publishedBefore']==state['published'] and not state['published'].get('recoveryRequired'),
         'Published baseline changed; require reviewed recovery')
    contexts=contexts_for(a,evidence,config,now)
    io=(make_io(store,evidence,trusted['operation']) if make_io else ServiceIO(
        GoogleServiceIO(identities.google,store,clock=clock),AwsServiceIO(identities.aws,store,clock=clock),
        store,evidence,trusted['operation']))
    driver=ProviderDriver(contexts,io,evidence,source,trusted['operation'])
    controller=Controller(store,evidence,driver,trusted)
    if action=='查核既有批次':
        if a['phase']=='services-sent':phase=controller.inspect(ticket,int(clock()))
        else:phase=a['phase']
        return {'ticket':ticket,'phase':phase,'commandsSent':0,'completed':False}
    need(action=='執行已核准批次','Unsupported action')
    approval={'ticket':ticket,'actor':'jessicaKY','confirmed':True,'expiresAt':a['plan']['expiresAt']}
    deadline=min(a['plan']['expiresAt'],now+1200)
    # Each mutation is sent once. Bounded pending reads may continue a known ID.
    while int(clock())<deadline:
        current,_=store.read();a=current['active'];phase=a['phase']
        if phase in ('services-prepared','services-next'):
            if phase=='services-prepared':
                need(digest(io.observe_mcp())==config['mcp']['baseline']['snapshotSha256'],
                     'MCP drifted; stop before pausing workers')
                io.verify_registry_image(config['mcp']['image'])
            controller.dispatch(ticket,approval,int(clock()))
        elif phase=='services-sent':
            outcome=controller.inspect(ticket,int(clock()))
            if outcome=='pending':sleep(10)
            elif outcome=='failed':raise ValueError('Existing operation failed; retain transaction')
        elif phase=='services-awaiting-completion':
            need(api('GET',PREFIX+'git/ref/heads/main',None)['object']['sha']==source,'Main moved before final acceptance')
            collect=final_collect or live_acceptance.collect
            key,report=collect(store,evidence,controller,ticket,config,env,clock)
            revision=controller.complete(ticket,key,int(clock()))
            return {'completed':True,'ticket':ticket,'stateCommit':revision,'finalEvidence':key,
                    'verificationVersion':2,'entries':report['entries'],'humanAcceptanceConfirmed':False}
        else:raise ValueError('Ambiguous or failed operation; inspect without resending')
    raise ValueError('Bounded wait ended; inspect existing result, never rerun the job')


def main():
    try:
        result=run(os.environ)
    except Exception as exc:
        print(json.dumps(release_errors.report(exc),ensure_ascii=False,sort_keys=True))
        return 1
    print(json.dumps(result,ensure_ascii=False,sort_keys=True))
    return 0

if __name__=='__main__':sys.exit(main())
