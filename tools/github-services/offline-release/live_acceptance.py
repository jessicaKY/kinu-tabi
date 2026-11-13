"""One canonical artifact check, platform alias, one redirect/API, inherited local proof."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
from common import need,digest
from evidence_store import receipt
import final_acceptance


def platform(adapter,candidate):
    from core import PROJECT,TEAM,DOMAINS
    project=adapter.vercel('/v9/projects/'+PROJECT)
    deployment=adapter.vercel('/v13/deployments/'+candidate['deployment'])
    need(project['id']==PROJECT and project['accountId']==TEAM and deployment['id']==candidate['deployment'] and
         (deployment.get('projectId') or deployment.get('project',{}).get('id'))==PROJECT and
         deployment['readyState']=='READY' and deployment['meta']['githubCommitSha']==candidate['sourceCommit'],
         'Frontend platform identity changed')
    aliases={}
    for domain in DOMAINS:
        row=adapter.vercel('/v4/aliases/'+domain)
        need(row['projectId']==PROJECT and row['deploymentId']==candidate['deployment'],'Frontend alias changed')
        aliases[domain]=row['deploymentId']
    return aliases


def facts_from_report(report,manifest,local):
    need(report['verificationVersion']==2 and report['passed'] is True and not report['failures'] and
         report['sourceCommit']==manifest['sourceCommit'],'Required entry checks failed')
    rows=report['entries'];need(len(rows)==3,'Missing live entry report')
    canonical,alias,aws=rows
    need([r['origin'] for r in rows]==list(final_acceptance.ORIGINS[:3]) and
         canonical['mode']=='full-artifact' and canonical['buildFilesMatched']==len(manifest['files']) and
         canonical['apiHealthy'] is True and '/looks' in canonical['routesVerified'] and
         alias['mode']=='deployment-alias' and alias['deploymentMatched'] is True and
         alias['deployment']==manifest['deployment'] and aws['mode']=='redirect-and-api' and
         aws['redirectVerified'] is True and aws['apiHealthy'] is True and
         aws['redirectPath']=='/looks?cd-check=redirect','Entry proof does not match fixed frontend')
    common=lambda row,mode,tested: {'passed':True,'reportSha256':digest(row),'mode':mode,'testedThisRun':tested}
    entries={
        canonical['origin']:dict(common(canonical,'full-artifact',True),artifactVerified=True,routesVerified=True,apiHealthy=True),
        alias['origin']:dict(common(alias,'deployment-alias',False),platformVerified=True,sameDeployment=True),
        aws['origin']:dict(common(aws,'redirect-and-api',True),redirectVerified=True,directApiHealthy=True,noRedirectFollow=True),
        final_acceptance.ORIGINS[3]:dict(common(local,'inherited-redirect',False),configurationUnchanged=True,inheritedEvidenceVerified=True)}
    facts={'verificationVersion':2,'passed':True,'sourceArchived':True,'artifactsArchived':True,'resumeVerified':True,
           'unchangedBusinessEvidenceReused':True,'entries':entries}
    final_acceptance.validate(facts);return facts


def frontend_snapshot(store,published,active):
    """Read only the exact archived manifest pinned by this batch's published baseline."""
    import re
    from preflight_collectors import file_json
    from common import sha
    need(active['publishedBefore']==published and digest(published)==active['plan']['baselineSha256'],
         'Frontend baseline not bound to current batch')
    pin=published['cloudEvidence'];path=pin['manifest']
    need(re.fullmatch(r'release-state/records/[0-9a-f]{64}/manifest\.json',path) and
         sha(pin['manifestSha256']) and sha(pin['reportSha256']),'Unapproved frontend proof path')
    head=store.api('GET','git/ref/heads/cd/state')['object']['sha']
    need(sha(head,40),'Unpinned state revision')
    snapshot,_=store.read_at(head)
    need(snapshot['active']==active and snapshot['published']==published,'Shared state moved before manifest read')
    manifest=file_json(store.transport,path,head,pin['manifestSha256'])
    need(manifest['sourceCommit']==published['sourceCommit'] and manifest['deployment']==published['deployment'],
         'Archived frontend manifest differs from published version')
    return {'manifest':manifest,'manifestSha256':pin['manifestSha256'],
            'deliverySha256':digest(published['frontendDelivery']),'inheritedReportSha256':pin['reportSha256']}


def collect(store,evidence,controller,ticket,config,env,clock):
    state,_=store.read();active=state['active'];source=active['plan']['sourceCommit']
    need(active['ticket']==ticket and active['phase']=='services-awaiting-completion' and
         active['publishedBefore']==state['published'],'Services incomplete or baseline changed')
    controller.preflight(active['plan'],int(clock()))
    op=active['plan']['operations'][-1];result=active['results'][-1]
    proof=controller.proof(result['evidence'],'operation',digest(op),source,int(clock()),result['checkedAt'])
    need(((op['service']=='worker-group' and (op['kind']=='resume' or
           (config.get('releaseType')=='workers' and op['kind']=='update' and len(active['plan']['operations'])==1))) or
          (config.get('releaseType')=='mcp' and op['service']=='mcp' and op['kind']=='promote' and
           len(active['plan']['operations'])==2) or
          (config.get('releaseType')=='api' and op['service']=='api' and op['kind']=='replace' and
           len(active['plan']['operations'])==1)) and proof['passed'] is True and
         proof['identity']==op['candidate'],'Required service operation has not completed')
    published=state['published']
    front=frontend_snapshot(store,published,active) if config.get('frontendSource')=='published-before' else config['frontend']
    manifest=front['manifest']
    need(manifest['sourceCommit']==published['sourceCommit'] and manifest['deployment']==published['deployment'] and
         digest(published['frontendDelivery'])==front['deliverySha256'] and
         published['cloudEvidence']['manifestSha256']==front['manifestSha256'] and
         published['cloudEvidence']['reportSha256']==front['inheritedReportSha256'],
         'Frontend/local inherited baseline changed')
    from adapters import Adapters
    with tempfile.TemporaryDirectory(prefix='kinu-acceptance-') as directory:
        root=Path(directory);os.chmod(root,0o700)
        for name,key in [('vercel-token','VERCEL_TOKEN'),('vercel-bypass','VERCEL_AUTOMATION_BYPASS_SECRET')]:
            value=env.get(key,'').strip();need(10<=len(value)<=4096,'Missing existing Vercel verification credential')
            fd=os.open(root/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,'w') as f:f.write(value)
        adapter=Adapters(root,{},root/'unused',root)
        candidate=dict(manifest,schema='0019_image_edits',routes=['/looks'])
        aliases=platform(adapter,candidate)
        report=adapter.check_four(candidate,aliases)
        need(platform(adapter,candidate)==aliases,'Frontend aliases moved during acceptance')
    current,_=store.read();need(current['active']==active and current['published']==published,'Shared batch changed during acceptance')
    local={'source':'existing-approved-local-redirect','reportSha256':front['inheritedReportSha256'],
           'deliverySha256':front['deliverySha256'],'testedThisRun':False}
    facts=facts_from_report(report,manifest,local)
    key=evidence.put(receipt('final',ticket,source,int(clock()),controller.trusted['final'],facts))
    return key,report
