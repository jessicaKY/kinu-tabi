"""Fixed, image-only API replacement. No cloud or host I/O."""
from common import need, exact, digest, sha

ROLES=('hold-expiry','lifecycle-worker','payment-reconcile','try-on-worker')
COMMAND=['uvicorn','app.main:app','--host','0.0.0.0','--port','8000']
INSTANCE='i-0822339ee16c1a738'
ROOT='/opt/kinu/cd'

def image(v):return isinstance(v,str) and v.startswith('sha256:') and sha(v[7:])

def validate(p,now):
    exact(p,'version sourceCommit createdAt expiresAt instance baseline candidate archive maintenanceApproved')
    need(p['version']==1 and sha(p['sourceCommit'],40) and p['instance']==INSTANCE,'Invalid API release identity')
    need(type(p['createdAt']) is int and type(p['expiresAt']) is int and
         p['createdAt']<=now<p['expiresAt']<=p['createdAt']+3600,'API plan expired')
    need(p['maintenanceApproved'] is True,'API maintenance impact must be accepted')
    b=p['baseline'];exact(b,'containerId imageId configurationSha256 composeFiles composeOrder others')
    need(sha(b['containerId']) and image(b['imageId']) and sha(b['configurationSha256']),'Missing API baseline')
    need(isinstance(b['composeOrder'],list) and b['composeOrder'] and
         len(b['composeOrder'])==len(set(b['composeOrder'])) and set(b['composeOrder'])==set(b['composeFiles']),
         'Compose chain incomplete')
    import re
    for path,value in b['composeFiles'].items():
        need(re.fullmatch(r'/opt/kinu/[A-Za-z0-9_./-]+',path) and '..' not in path.split('/') and sha(value),
             'Invalid protected compose file')
    need(set(b['others'])==set(ROLES),'All unchanged worker identities required')
    for v in b['others'].values():
        exact(v,'containerId imageId configurationSha256 startedAt restarts')
        need(sha(v['containerId']) and image(v['imageId']) and sha(v['configurationSha256']) and
             isinstance(v['startedAt'],str) and v['startedAt'] and type(v['restarts']) is int and v['restarts']>=0,
             'Incomplete unchanged worker evidence')
    c=p['candidate'];exact(c,'imageId sourceMapSha256 markerSha256')
    need(image(c['imageId']) and c['imageId']!=b['imageId'] and sha(c['sourceMapSha256']) and sha(c['markerSha256']),
         'A distinct archived API image and provenance are required')
    a=p['archive'];exact(a,'sha256 bytes')
    need(sha(a['sha256']) and type(a['bytes']) is int and 0<a['bytes']<=512000000,'API archive unverified')
    return p

def operation(p,now):
    validate(p,now)
    return {'id':'api-replace','service':'api','kind':'replace','candidate':{'imageId':p['candidate']['imageId']},
            'previous':{'imageId':p['baseline']['imageId']},'configurationSha256':p['baseline']['configurationSha256']}

def replace(p,host,journal,now):
    """Never restart/retry/kill after an uncertain drain. Durable journal precedes writes."""
    validate(p,now);host.preflight(p)
    host.authority()
    journal('api-graceful-stop-requested',{'containerId':p['baseline']['containerId']})
    host.stop(p['baseline']['containerId'])
    host.verify_stopped(p)
    journal('api-drained',{'containerId':p['baseline']['containerId']})
    host.authority()
    journal('api-replacement-requested',{'imageId':p['candidate']['imageId']})
    host.replace(p)
    result=host.verify_candidate(p)
    exact(result,'imageId configurationSha256 schema healthy otherServicesUnchanged markerSha256')
    need(result=={'imageId':p['candidate']['imageId'],'configurationSha256':p['baseline']['configurationSha256'],
         'schema':'0019_image_edits','healthy':True,'otherServicesUnchanged':True,
         'markerSha256':p['candidate']['markerSha256']},'API candidate acceptance failed')
    journal('api-host-verified',result)
    return result
