"""Read back approved IAM setup; output only scoped, non-secret evidence."""
from datetime import datetime, timezone
import hashlib
import json
import gcp_identity_setup as setup

def need(ok, message):
    if not ok: raise ValueError(message)

def roles_for(policy, member):
    bindings = [b for b in policy.get('bindings', []) if member in b.get('members', [])]
    need(all(not b.get('condition') for b in bindings), 'Unexpected binding condition; inspect')
    return sorted(b['role'] for b in bindings)

def verify():
    run = setup.run
    p = setup.PROJECT
    member = 'serviceAccount:' + setup.SA
    role_prefix = 'projects/' + p + '/roles/'
    account = run(['iam','service-accounts','describe',setup.SA])
    need(account['email'] == setup.SA and not account.get('disabled'), 'Publisher identity not active')
    keys = run(['iam','service-accounts','keys','list','--iam-account='+setup.SA])
    need(not any(k.get('keyType') == 'USER_MANAGED' for k in keys), 'Unexpected long-lived key')
    pool = run(['iam','workload-identity-pools','describe',setup.POOL,'--location=global'])
    provider = run(['iam','workload-identity-pools','providers','describe',setup.PROVIDER,
        '--workload-identity-pool='+setup.POOL,'--location=global'])
    need(pool['state']=='ACTIVE' and not pool.get('disabled') and provider['state']=='ACTIVE'
         and not provider.get('disabled'), 'Federation is not active')
    need(provider['oidc']['issuerUri'].rstrip('/') == 'https://token.actions.githubusercontent.com', 'Wrong issuer')
    need(not provider['oidc'].get('allowedAudiences'), 'Unexpected token audience override')
    need(provider['attributeCondition'] == setup.CONDITION, 'Trust condition differs from approved plan')
    mappings = dict(x.split('=',1) for x in setup.MAPPING.split(','))
    need(provider['attributeMapping'] == mappings, 'Attribute mapping differs')
    for name, permissions in [('kinuMcpServiceUpdater',['run.services.get','run.services.update']),
                              ('kinuMcpOperationReader',['run.operations.get'])]:
        role = run(['iam','roles','describe',name])
        need(not role.get('deleted') and role['stage']=='GA' and
             sorted(role['includedPermissions'])==sorted(permissions), 'Unexpected custom role permissions: '+name)
    publisher_policy = run(['iam','service-accounts','get-iam-policy',setup.SA])
    bindings = publisher_policy.get('bindings',[])
    need(len(bindings)==1 and bindings[0]['role']=='roles/iam.workloadIdentityUser'
         and bindings[0]['members']==[setup.PRINCIPAL] and not bindings[0].get('condition'),
         'Publisher impersonation binding differs')
    service_policy = run(['run','services','get-iam-policy',setup.SERVICE,'--region='+setup.REGION])
    need(roles_for(service_policy,member)==[role_prefix+'kinuMcpServiceUpdater'], 'Service scope differs')
    project_policy = run(['projects','get-iam-policy',p])
    need(roles_for(project_policy,member)==[role_prefix+'kinuMcpOperationReader'], 'Project scope differs')
    runtime_policy = run(['iam','service-accounts','get-iam-policy',setup.RUNTIME])
    need(roles_for(runtime_policy,member)==['roles/iam.serviceAccountUser'], 'Runtime scope differs')
    registry_policy = run(['artifacts','repositories','get-iam-policy','kinu-mcp-test','--location='+setup.REGION])
    need(roles_for(registry_policy,member)==['roles/artifactregistry.reader'], 'Registry scope differs')
    service = run(['run','services','describe',setup.SERVICE,'--region='+setup.REGION])
    revision = 'kinu-tabi-mcp-test-scenes203-6d659fc'
    need(service['status']['latestReadyRevisionName']==revision, 'Ready revision changed')
    need(service['spec']['template']['spec']['serviceAccountName']==setup.RUNTIME, 'Runtime changed')
    traffic = service['status']['traffic']
    need(sum(x.get('percent',0) for x in traffic)==100 and
         all(x.get('percent',0)==0 or x.get('revisionName')==revision for x in traffic), 'Traffic changed')
    raw = (json.dumps(setup.plan(),sort_keys=True,separators=(',',':'))+'\n').encode()
    return {'passed':True,'plan':'GCP-CD-01','planSha256':hashlib.sha256(raw).hexdigest(),
        'verifiedAtUTC':datetime.now(timezone.utc).isoformat(),'project':p,'publisher':setup.SA,
        'pool':setup.POOL,'provider':setup.PROVIDER,'customRolesVerified':2,'bindingsVerified':5,
        'userManagedKeys':0,'service':setup.SERVICE,'revision':revision,'trafficPercent':100,
        'deployed':False,'newPaidResources':0,'githubOidcExchangeTested':False,
        'scope':'Exact roles and bindings read back; GitHub exchange/authorization tests remain'}

if __name__=='__main__':
    print('KINU_GCP_IDENTITY_VERIFIED:'+json.dumps(verify(),sort_keys=True,separators=(',',':')))
