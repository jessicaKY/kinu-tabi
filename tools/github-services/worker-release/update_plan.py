"""Routine updates of already fenced workers; never bootstrap or migrate data."""
import re
from common import need,exact,digest,sha
from legacy_idle import ROLES
ROOT='/opt/kinu/cd'
INSTANCE='i-0822339ee16c1a738'
def image(v):return isinstance(v,str) and v.startswith('sha256:') and sha(v[7:])
def validate(p,now):
    keys='version sourceCommit createdAt expiresAt instance baseline candidates archive maintenanceApproved'
    if 'sandboxPendingAllowance' in p:
        exact(p,keys+' sandboxPendingAllowance')
        allowance=p['sandboxPendingAllowance'];exact(allowance,'version orderHoldSha256')
        need(type(allowance['version']) is int and allowance['version']==1 and
             sha(allowance['orderHoldSha256']) and set(p['candidates'])=={'payment-reconcile'},
             'Sandbox exception must identify one exact payment worker update')
    else:exact(p,keys)
    need(p['version']==1 and sha(p['sourceCommit'],40) and p['instance']==INSTANCE,'Worker update identity invalid')
    need(type(p['createdAt']) is int and type(p['expiresAt']) is int and
         p['createdAt']<=now<p['expiresAt']<=p['createdAt']+3600,'Worker update expired')
    need(p['maintenanceApproved'] is True,'Brief worker pause must be approved')
    need(set(p['baseline'])=={'api',*ROLES} and 1<=len(p['candidates'])<=4 and
         set(p['candidates'])<=set(ROLES),'Unknown or missing worker role')
    for role,b in p['baseline'].items():
        exact(b,'containerId imageId configurationSha256 composeFiles composeOrder startedAt restarts')
        need(sha(b['containerId']) and image(b['imageId']) and sha(b['configurationSha256']) and
             isinstance(b['startedAt'],str) and b['startedAt'] and type(b['restarts']) is int and b['restarts']>=0,
             'Missing immutable baseline')
        need(isinstance(b['composeOrder'],list) and 1<=len(b['composeOrder'])<=20 and
             len(b['composeOrder'])==len(set(b['composeOrder'])) and set(b['composeOrder'])==set(b['composeFiles']),
             'Incomplete compose chain')
        for path,h in b['composeFiles'].items():
            need(re.fullmatch(r'/opt/kinu/[A-Za-z0-9_./-]+',path) and '..' not in path.split('/') and sha(h),
                 'Unapproved compose path')
    for role,c in p['candidates'].items():
        exact(c,'imageId sourceSha256 fenceSha256 markerSha256 sourceMapSha256 previousSourceSha256')
        need(image(c['imageId']) and c['imageId']!=p['baseline'][role]['imageId'] and
             all(sha(c[k]) for k in c if k!='imageId'),'Distinct archived worker and reviewed source required')
    exact(p['archive'],'sha256 bytes')
    need(sha(p['archive']['sha256']) and type(p['archive']['bytes']) is int and
         0<p['archive']['bytes']<=512000000,'Invalid worker archive')
    return p

def operation(p,now):
    validate(p,now)
    return {'id':'workers-update','service':'worker-group','kind':'update',
        'candidate':{'images':{r:c['imageId'] for r,c in p['candidates'].items()}},
        'previous':{'images':{r:p['baseline'][r]['imageId'] for r in p['candidates']}},
        'configurationSha256':digest(p['baseline'])}

def replace(p,host,journal,now):
    validate(p,now);host.preflight(p)
    for role in sorted(p['candidates']):
        host.authority();journal('freeze-requested',{'service':role});host.freeze(role)
    host.drain()
    journal('workers-drained',{'services':sorted(p['candidates'])})
    for role in sorted(p['candidates']):
        host.authority();host.verify_drained(role)
        journal('stop-requested',{'service':role,'containerId':p['baseline'][role]['containerId']})
        host.stop(role);host.verify_stopped(role)
        host.authority();journal('switch-image-requested',{'service':role,'imageId':p['candidates'][role]['imageId']})
        host.switch(role)
        journal('replacement-requested',{'service':role});host.replace(role)
        host.verify_candidate(role)
    host.verify_unchanged()
    proof=host.acceptance()
    journal('paused-candidates-verified',{'evidence':digest(proof)})
    for role in sorted(p['candidates']):
        host.authority();host.verify_candidate(role)
        journal('resume-requested',{'service':role,'evidence':digest(proof)})
        host.resume(role,digest(proof))
    result=host.verify_resumed()
    need(result==expected(p),'Worker update/resume result changed')
    journal('workers-update-complete',result)
    return result

def expected(p):
    return {'images':{r:c['imageId'] for r,c in p['candidates'].items()},
        'configurationSha256':digest(p['baseline']),'schema':'0019_image_edits',
        'apiHealthy':True,'otherServicesUnchanged':True,'resumeVerified':True,
        'markers':{r:c['markerSha256'] for r,c in p['candidates'].items()}}
