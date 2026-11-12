"""AWS-CD-01 read-only preflight/readback. No mutation or SendCommand API.

The only live entry point is read-only. Permission approval, shared lock and a
separately reviewed one-shot setter remain prerequisites for future setup.
"""
import hashlib
import json
from pathlib import Path
from urllib.parse import unquote

ACCOUNT='478815938270'
REGION='ap-east-2'
INSTANCE='i-0822339ee16c1a738'
PROVIDER=f'arn:aws:iam::{ACCOUNT}:oidc-provider/token.actions.githubusercontent.com'
ROLE='kinu-github-services-publisher'
DOCUMENT='KinuPublishApprovedService'
POLICY='KinuFixedServiceRelease'

class Stop(ValueError):pass
def need(ok,message):
    if not ok:raise Stop(message)
def canonical(value):return (json.dumps(value,sort_keys=True,separators=(',',':'))+'\n').encode()
def digest(value):return hashlib.sha256(canonical(value)).hexdigest()
def decode_policy(value):return json.loads(unquote(value)) if isinstance(value,str) else value

def absent_only(call,missing_code,**kwargs):
    try:return call(**kwargs)
    except Exception as exc:
        # AccessDenied, throttling, transport and malformed errors must never mean absent.
        if getattr(exc,'response',{}).get('Error',{}).get('Code')==missing_code:return None
        raise

def observe(iam,ssm,sts):
    account=sts.get_caller_identity()['Account']
    need(account==ACCOUNT,'AWS帳戶不符，停止')
    provider=absent_only(iam.get_open_id_connect_provider,'NoSuchEntity',OpenIDConnectProviderArn=PROVIDER)
    role=absent_only(iam.get_role,'NoSuchEntity',RoleName=ROLE)
    document=absent_only(ssm.get_document,'InvalidDocument',Name=DOCUMENT,DocumentFormat='JSON')
    role_info=None
    if role is not None:
        attached=iam.list_attached_role_policies(RoleName=ROLE)
        inline=iam.list_role_policies(RoleName=ROLE)
        need(not attached.get('IsTruncated') and not inline.get('IsTruncated'),'權限清單截斷，停止')
        policy=absent_only(iam.get_role_policy,'NoSuchEntity',RoleName=ROLE,PolicyName=POLICY)
        r=role['Role']
        role_info={'arn':r['Arn'],'trustPolicy':decode_policy(r['AssumeRolePolicyDocument']),
            'maxSessionDuration':r['MaxSessionDuration'],'attachedPolicies':attached['AttachedPolicies'],
            'inlineNames':inline['PolicyNames'],'permissionsBoundary':r.get('PermissionsBoundary'),
            'inlinePolicy':decode_policy(policy['PolicyDocument']) if policy is not None else None}
    instance=ssm.describe_instance_information(Filters=[{'Key':'InstanceIds','Values':[INSTANCE]}])
    need(not instance.get('NextToken'),'主機查詢截斷，停止')
    instances=[{'instanceId':x['InstanceId'],'pingStatus':x['PingStatus'],
                'platformType':x['PlatformType'],'agentVersion':x['AgentVersion']}
               for x in instance['InstanceInformationList']]
    return {'account':account,'region':REGION,
        'provider':None if provider is None else {'url':provider['Url'],'clientIDs':provider['ClientIDList']},
        'role':role_info,'document':None if document is None else {
            'name':document['Name'],'version':document['DocumentVersion'],
            'type':document['DocumentType'],'status':document['Status'],
            'content':json.loads(document['Content']),'attachments':document.get('AttachmentsContent',[]),
            'requires':document.get('Requires',[])},
        'instances':instances,'writes':0,'hostCommands':0}

def validate_candidate(candidate,document):
    need(candidate['id']=='AWS-CD-01' and candidate['account']==ACCOUNT and candidate['region']==REGION
         and candidate['instance']==INSTANCE and candidate['roleName']==ROLE and
         candidate['inlinePolicyName']==POLICY and candidate['ssmDocumentName']==DOCUMENT,'候選範圍不符')
    need(candidate['ssmDocumentSha256']==digest(document),'固定文件hash不符')

def preflight(observed,candidate,document):
    validate_candidate(candidate,document)
    need(observed['account']==ACCOUNT and observed['region']==REGION,'觀測範圍不符')
    need(observed['provider'] is None and observed['role'] is None and observed['document'] is None,
         '同名資源已存在，須先核對；不覆蓋、不自動續跑半套設定')
    instances=observed['instances']
    need(len(instances)==1 and instances[0]['instanceId']==INSTANCE and
         instances[0]['pingStatus']=='Online' and instances[0]['platformType']=='Linux','指定SSM主機未就緒')
    try:version=tuple(int(x) for x in instances[0]['agentVersion'].split('.'))
    except ValueError:raise Stop('Agent版本格式不符')
    need(version>=(3,3,2746,0),'Agent版本不支援本候選ENV_VAR要求')
    # The four requests are preview data, never dispatched by this module.
    actions=[
        {'api':'iam.CreateOpenIDConnectProvider','parameters':{'Url':candidate['provider']['url'],
            'ClientIDList':candidate['provider']['clientIDList']}},
        {'api':'iam.CreateRole','parameters':{'RoleName':ROLE,
            'AssumeRolePolicyDocument':candidate['trustPolicy'],'MaxSessionDuration':3600}},
        {'api':'iam.PutRolePolicy','parameters':{'RoleName':ROLE,'PolicyName':POLICY,
            'PolicyDocument':candidate['permissions']}},
        {'api':'ssm.CreateDocument','parameters':{'Name':DOCUMENT,'DocumentType':'Command',
            'DocumentFormat':'JSON','Content':document}}]
    return {'plan':'AWS-CD-01','candidateSha256':digest(candidate),'documentSha256':digest(document),
        'observedSha256':digest(observed),'preflightPassed':True,'actionsPreview':actions,
        'writes':0,'deployment':False,'authorized':False,'sharedLockAcquired':False}

def readback(observed,candidate,document):
    validate_candidate(candidate,document)
    need(observed['account']==ACCOUNT and observed['region']==REGION,'讀回帳戶／區域不符')
    provider=observed['provider'];role=observed['role'];doc=observed['document']
    need(provider is not None and role is not None and doc is not None,'設定不完整')
    need(provider['url'].removeprefix('https://')=='token.actions.githubusercontent.com' and
         provider['clientIDs']==['sts.amazonaws.com'],'OIDC信任端點或audience不符')
    need(role['arn']==f'arn:aws:iam::{ACCOUNT}:role/{ROLE}' and
         role['trustPolicy']==candidate['trustPolicy'] and role['maxSessionDuration']==3600,'角色信任條件不符')
    need(role['attachedPolicies']==[] and role['inlineNames']==[POLICY] and
         role['permissionsBoundary'] is None and role['inlinePolicy']==candidate['permissions'],
         '角色有額外或不同權限，不自動修改')
    need(doc['name']==DOCUMENT and doc['version']=='1' and doc['type']=='Command' and
         doc['status']=='Active' and doc['content']==document and
         doc['attachments']==[] and doc['requires']==[],'固定文件內容、版本或相依不符')
    return {'plan':'AWS-CD-01','candidateSha256':digest(candidate),'configurationReadbackPassed':True,
        'writes':0,'stsExchangeTested':False,'hostInstalled':False,'deployment':False,
        'sharedLockIntegrationVerified':False}

if __name__=='__main__':
    import argparse
    from datetime import datetime,timezone
    p=argparse.ArgumentParser();p.add_argument('--mode',choices=['preflight','readback'],default='preflight')
    p.add_argument('--candidate',required=True);p.add_argument('--document',required=True);a=p.parse_args()
    import boto3
    from botocore.config import Config
    config=Config(connect_timeout=10,read_timeout=20,retries={'total_max_attempts':1})
    candidate=json.loads(Path(a.candidate).read_text());document=json.loads(Path(a.document).read_text())
    validate_candidate(candidate,document)
    observed=observe(boto3.client('iam',region_name=REGION,config=config),
        boto3.client('ssm',region_name=REGION,config=config),boto3.client('sts',region_name=REGION,config=config))
    result=(preflight if a.mode=='preflight' else readback)(observed,candidate,document)
    print(json.dumps({'observedAtUTC':datetime.now(timezone.utc).isoformat(),'observed':observed,'result':result},sort_keys=True))
