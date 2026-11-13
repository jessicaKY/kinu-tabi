"""Reconstruct bounded runtime contexts without persisting provider templates."""
import copy
from common import need,digest,sha,exact
import mcp_plan
import worker_bootstrap


def mcp_summary(plan,baseline):
    exact(baseline,'snapshotSha256 protectedSha256 image revision'+(' trafficTag' if 'trafficTag' in baseline else ''))
    old_tag=baseline.get('trafficTag')
    need(old_tag is None or (mcp_plan.re.fullmatch(mcp_plan.SERVICE_ID+r'-cd-[0-9a-f]{20}',baseline['revision']) and
         old_tag=='cd-'+baseline['revision'].removeprefix(mcp_plan.SERVICE_ID+'-cd-')[:12]),'MCP baseline tag mismatch')
    need(sha(baseline['snapshotSha256']) and sha(baseline['protectedSha256']) and
         mcp_plan.image(baseline['image']) and mcp_plan.revision(baseline['revision']) and
         plan['baselineSha256']==baseline['snapshotSha256'],'MCP baseline metadata mismatch')
    ticket=digest(plan);candidate=mcp_plan.SERVICE_ID+'-cd-'+ticket[:20];tag='cd-'+ticket[:12]
    return {'mode':'offline-preparation','ticket':ticket,'previousRevision':baseline['revision'],
        'candidateRevision':candidate,'candidateImage':plan['image'],'tag':tag,
        'protectedSha256':baseline['protectedSha256'],
        'stagedTraffic':[mcp_plan.target(baseline['revision'],100,old_tag),mcp_plan.target(candidate,0,tag)],
        'promotedTraffic':[mcp_plan.target(candidate,100,tag)],'expiresAt':plan['expiresAt']}


def create(source,now,baseline,workers,mcp,proofs):
    """Inputs are fixed versioned metadata plus freshly verified CI/quota receipts."""
    need(sha(source,40) and sha(baseline),'Source or shared baseline missing')
    b=copy.deepcopy(workers['plan'])
    b.update(sourceCommit=source,createdAt=now,expiresAt=now+3600,ciEvidence=proofs['ci'])
    compiled=worker_bootstrap.compile_plan(b,now)
    images={r:x['candidateImage'] for r,x in b['services'].items()}
    previous={r:x['previousImage'] for r,x in b['services'].items()}
    worker_ops=[{'id':'workers-'+kind,'service':'worker-group','kind':kind,
        'candidate':{'images':images},'previous':{'images':previous},
        'configurationSha256':digest(compiled['services'])} for kind in ('bootstrap','resume')]
    p={'version':1,'sourceCommit':source,'image':mcp['image'],'baselineSha256':mcp['baseline']['snapshotSha256'],
       'createdAt':now,'expiresAt':now+3600,'ciEvidence':proofs['ci'],'archiveEvidence':proofs['archives'],
       'restoreEvidence':proofs['archives'],'compatibilityEvidence':proofs['compatibility'],'quotaEvidence':proofs['quota']}
    c=mcp_summary(p,mcp['baseline'])
    mcp_ops=[{'id':'mcp-'+kind,'service':'mcp','kind':kind,
        'candidate':{'image':c['candidateImage'],'revision':c['candidateRevision']},
        'previous':{'image':mcp['baseline']['image'],'revision':c['previousRevision']},
        'configurationSha256':c['protectedSha256']} for kind in ('stage','promote')]
    operations=[worker_ops[0],*mcp_ops,worker_ops[1]]
    contexts={op['id']:{'intentSha256':digest(op),'bootstrapPlan':b} for op in worker_ops}
    contexts.update({op['id']:{'intentSha256':digest(op),'plan':p,'compiled':c} for op in mcp_ops})
    plan={'version':1,'sourceCommit':source,'baselineSha256':baseline,'createdAt':now,'expiresAt':now+3600,
          'operations':operations,'evidence':{}}
    return plan,contexts


def check(contexts,plan,now):
    need(set(contexts)=={op['id'] for op in plan['operations']},'Runtime contexts incomplete')
    for op in plan['operations']:
        ctx=contexts[op['id']]
        need(ctx['intentSha256']==digest(op),'Runtime operation mismatch')
        if op['service']=='worker-group':
            exact(ctx,'intentSha256 bootstrapPlan');b=ctx['bootstrapPlan']
            c=worker_bootstrap.compile_plan(b,now)
            need(b['sourceCommit']==plan['sourceCommit'] and b['expiresAt']==plan['expiresAt'] and
                 digest(c['services'])==op['configurationSha256'] and
                 {r:i['candidateImage'] for r,i in b['services'].items()}==op['candidate']['images'] and
                 {r:i['previousImage'] for r,i in b['services'].items()}==op['previous']['images'],
                 'Worker context changed')
        else:
            exact(ctx,'intentSha256 plan compiled');p,c=ctx['plan'],ctx['compiled']
            expected=mcp_summary(p,{'snapshotSha256':p['baselineSha256'],
                'protectedSha256':op['configurationSha256'],**op['previous']})
            need(c==expected and p['sourceCommit']==plan['sourceCommit'] and p['expiresAt']==plan['expiresAt'] and
                 {'image':c['candidateImage'],'revision':c['candidateRevision']}==op['candidate'],
                 'MCP context changed or contains raw provider settings')
    need(contexts['workers-bootstrap']['bootstrapPlan']==contexts['workers-resume']['bootstrapPlan'] and
         contexts['mcp-stage']['plan']==contexts['mcp-promote']['plan'],'Paired contexts changed')
