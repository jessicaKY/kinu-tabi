"""Read verified CI and pinned archive records; never accept arbitrary pass flags."""
import base64
import hashlib
import json
from common import need,digest,sha,exact,fresh
from evidence_store import receipt
from service_controller import subject,PREFLIGHT
from shared_store import PREFIX,blob_sha


def file_json(api,path,commit,expected):
    need(sha(commit,40) and sha(expected),'Unpinned proof')
    value=api('GET',PREFIX+'contents/'+path+'?ref='+commit,None)
    need(value['path']==path and value['type']=='file' and value['encoding']=='base64','Wrong proof file')
    raw=base64.b64decode(value['content'])
    need(blob_sha(raw)==value['sha'] and hashlib.sha256(raw).hexdigest()==expected,'Archive manifest changed')
    return json.loads(raw)


def collect_ci(api,source,run_id,policy):
    import github_ci
    proof=github_ci.collect(policy,source,run_id,1,api=lambda p:api('GET','/'+p,None))
    need(proof['passed'] and proof['sourceCommit']==source,'Independent CI failed')
    return {'sourceCommit':source,'conclusion':'success','runId':run_id,'attempt':1}


def collect_archives(api,state,config):
    pins=config['archivePins']
    need(isinstance(pins,list) and len(pins)==3,'Original AWS, worker and MCP archives required')
    need({p['plan'] for p in pins}=={'CD-IMAGE-PRESERVE-01','CD-WORKER-IMAGE-PRESERVE-01','CD-MCP-IMAGE-PRESERVE-01'},'Archive roles duplicated')
    records=state.get('serviceImageArchives',[]);manifests={}
    for pin in pins:
        exact(pin,'plan commit path manifestSha256 recordSha256')
        matches=[r for r in records if r.get('plan')==pin['plan'] and r.get('commit')==pin['commit']]
        need(len(matches)==1 and digest(matches[0])==pin['recordSha256'],'Verified preservation receipt missing')
        record=matches[0]
        manifest=file_json(api,pin['path'],pin['commit'],pin['manifestSha256']);manifests[pin['plan']]=manifest
        if pin['plan']=='CD-MCP-IMAGE-PRESERVE-01':
            need(record['sensitiveReviewPassed'] is True and record['isolatedLoadVerified'] is True and
                 manifest['sensitiveReviewPassed'] is True and manifest['isolatedLoadVerified'] is True and
                 manifest['objects']==record['objects'] and len(record['downloads'])==2 and
                 all(x['downloadVerified'] is True for x in record['downloads']), 'MCP archive unverified')
        else:
            need(pin['plan'] in ('CD-IMAGE-PRESERVE-01','CD-WORKER-IMAGE-PRESERVE-01') and
                 record['downloadVerified'] is True and record['sensitiveLayerReviewPassed'] is True and
                 record['restoreLoadVerified'] is True and manifest['sensitiveLayerReviewPassed'] is True and
                 manifest['restoreLoadVerified'] is True,'AWS archive unverified')
    original=manifests['CD-IMAGE-PRESERVE-01'];worker=manifests['CD-WORKER-IMAGE-PRESERVE-01']
    planned=config['workers']['plan']
    need(set(planned['services'])==set(worker['services']),'Worker archive roles differ')
    for role,item in planned['services'].items():
        need(item['candidateImage']==worker['services'][role]['imageId'] and
             item['previousImage']==original['services'][role]['imageId'],'Image not in restored archive')
    need(all(planned['archive'][k]==worker['archive'][k] for k in ('sha256','bytes')) and
         planned['archive']['sourceCommit']==worker['workerSourceCommit'] and
         planned['archive']['reviewEvidence']==worker['reviewSha256'] and
         planned['archive']['restoreEvidence']==worker['restoreSha256'],'Worker provenance changed')
    mcp=manifests['CD-MCP-IMAGE-PRESERVE-01'];objects={o['kind']:o for o in mcp['objects']}
    from mcp_plan import IMAGE_PREFIX
    need(set(objects)=={'original','candidate'} and
         config['mcp']['image']==IMAGE_PREFIX+objects['candidate']['manifestDigest'].removeprefix('sha256:') and
         config['mcp']['baseline']['image']==IMAGE_PREFIX+objects['original']['manifestDigest'].removeprefix('sha256:'),
         'MCP image not in reviewed archive')
    return {'candidateSaved':True,'previousSaved':True,'restoreVerified':True,'sensitiveReviewPassed':True}


def collect_quota(quota,capacity,now):
    # The signed-in owner supplies the fresh billing-page readback. APIs do not
    # expose every free-tier bucket. Do not claim these are automated API facts.
    exact(quota,'checkedAt computeUsedUSD computeLimitUSD noPaidOverage')
    fresh(quota['checkedAt'],now,3600)
    need(type(quota['computeUsedUSD']) in (int,float) and 0<=quota['computeUsedUSD']<9.5 and
         quota['computeLimitUSD']==12 and quota['noPaidOverage'] is True,'Compute capacity unavailable')
    exact(capacity,'checkedAt actionsStoredBytes actionsReserveBytes lfsStoredBytes lfsDownloadBytes '
                   'registryStoredBytes registryAdditionalBytes zeroPaidOverageBudget')
    fresh(capacity['checkedAt'],now,3600)
    names='actionsStoredBytes actionsReserveBytes lfsStoredBytes lfsDownloadBytes registryStoredBytes registryAdditionalBytes'.split()
    need(all(type(capacity[k]) is int and capacity[k]>=0 for k in names) and
         capacity['actionsReserveBytes']>=10000000 and
         capacity['actionsStoredBytes']+capacity['actionsReserveBytes']<=400000000 and
         capacity['lfsStoredBytes']<8000000000 and capacity['lfsDownloadBytes']<8000000000 and
         capacity['registryStoredBytes']+capacity['registryAdditionalBytes']<=400000000 and
         capacity['zeroPaidOverageBudget'] is True,'Storage capacity unknown or outside reviewed margin')
    return {'withinBudget':True,'paidOverageAllowed':False}


def seal(evidence,plan,facts,collector,now):
    need(set(facts)==set(PREFLIGHT),'Preflight proofs incomplete')
    bound=dict(facts);bound['archives']=dict(facts['archives'],subject=subject(plan))
    return {k:evidence.put(receipt(k,subject(plan),plan['sourceCommit'],now,collector,v)) for k,v in bound.items()}


def collect_installation(state,config):
    expected=config['hostRuntime'];proof=state.get('servicePrerequisites',{}).get(expected['plan'],{})
    need(all(proof.get(k)==expected[k] for k in ('plan','planSha256','bundleSha256','loaderSha256','runtimeDocument')) and
         proof.get('imagesLoaded') is True and proof.get('executorEnabled') is True and
         proof.get('servicesUnchanged') is True and proof.get('privateKeyExported') is False and
         proof.get('archiveSha256')==config['workers']['plan']['archive']['sha256'] and
         proof.get('images')=={r:v['candidateImage'] for r,v in config['workers']['plan']['services'].items()},
         'Reviewed host runtime is not installed and verified')
    return True
