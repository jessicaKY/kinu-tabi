"""Generate local review artifacts from already collected non-secret metadata."""
import hashlib
import json
from pathlib import Path
from release_plan import ACCOUNT, REGION, INSTANCE, ROLES, canonical, need
from ssm_contract import DOCUMENT_BODY, DOCUMENT_ARN, INSTANCE_ARN
from archive_check import save_preview

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
OUT=ROOT/'output/cd-services-20261112'

def build_inventory(new,old,source):
    need(new['commandId']=='63c597a1-f794-40e2-82af-d4380a18de3e','不是交接的唯讀命令')
    host=new['host']
    need(host['mutations'] is False and new['privateDataDownloaded'] is False,'盤點超出授權')
    need(host['configFiles']==old['configFiles'],'設定基準變更，不能沿用')
    need(set(host['services'])==set(ROLES),'服務範圍不符')
    services={}
    for role,item in host['services'].items():
        need(item['imageId']==old['services'][role]['imageId']==source['services'][role]['imageId'],
             '主機或來源映像不符')
        services[role]={
            'imageId':item['imageId'],'imageTag':item['image'],'platform':'linux/arm64',
            'sourceStatus':'archived-source-only','sourceCommit':'3b82c778df3737f62c7cace6f5db3ea4e7790b5d',
            'sourceFiles':len(source['services'][role]['files']),
            'sourceMapSha256':hashlib.sha256(canonical(source['services'][role])).hexdigest(),
            'imageArchiveStatus':'missing','offHostVerified':False,'restoreLoadVerified':False,
            'sensitiveLayerReviewPassed':False,'repoDigests':item['repoDigests'],
            'composeFiles':{p:host['configFiles'][p] for p in item['composeFiles']},
            'mounts':item['mounts'],'command':item['command'],'savePreview':save_preview(role,host),
            'configurationRestore':'hashes observed; secret env values and complete private config not archived here',
            'productionCompatible':False}
    need(all(x['bytes']==x['expectedBytes'] for x in new['pairedObjects']),'備份大小不符')
    return {'observedAtUTC':new['observedAtUTC'],'hostObservedAtUTC':host['observedAtUTC'],
        'ssmCommandId':new['commandId'],'sourceAndHostMatch':True,'configMatch':True,'services':services,
        'diskFreeBytesAtObservation':host['diskFreeBytes'],
        'sumImageSizesNotDeduplicated':sum(x['size'] for x in host['services'].values()),
        'uniqueLayerIds':len(set(l for x in host['services'].values() for l in x['layers'])),
        'backup':{'bucket':new['bucket'],'objectCount':new['backupObjects'],'bytes':new['backupBytes'],
            'latestManifest':new['latestManifest'],'manifest':new['manifest'],'pairedObjects':new['pairedObjects'],
            'deletionJournalMetadata':new['deletionJournalMetadata'],'versioning':new['versioning'],
            'lifecycle':new['lifecycle'],'existenceAndSizeChecked':True,'contentHashVerified':False,
            'restorePerformed':False,'pointInTimeRecoveryVerified':False,
            'deletionReplayVerified':False,'permanentArchive':False},
        'newHostCommands':0,'newPaidResources':0,'productionReady':False}

def policy():
    claims={'aud':'sts.amazonaws.com',
        'sub':'repo:jessicaKY@55948621/kinu-tabi@1410039264:ref:refs/heads/main',
        'repository_id':'1410039264','repository_owner_id':'55948621','actor_id':'55948621',
        'ref':'refs/heads/main','workflow':'KINU AWS service release'}
    trust={'Version':'2012-10-17','Statement':[{'Effect':'Allow',
        'Principal':{'Federated':f'arn:aws:iam::{ACCOUNT}:oidc-provider/token.actions.githubusercontent.com'},
        'Action':'sts:AssumeRoleWithWebIdentity',
        'Condition':{'StringEquals':{'token.actions.githubusercontent.com:'+k:v for k,v in claims.items()}}}]}
    permissions={'Version':'2012-10-17','Statement':[
        {'Sid':'OneDocumentOneInstance','Effect':'Allow','Action':'ssm:SendCommand',
         'Resource':[DOCUMENT_ARN,INSTANCE_ARN],'Condition':{'StringEquals':{'aws:RequestedRegion':REGION}}},
        {'Sid':'ReadFixedDocument','Effect':'Allow','Action':['ssm:GetDocument','ssm:DescribeDocument'],
         'Resource':DOCUMENT_ARN,'Condition':{'StringEquals':{'aws:RequestedRegion':REGION}}},
        {'Sid':'InvocationReadRegional','Effect':'Allow','Action':'ssm:GetCommandInvocation',
         'Resource':'*','Condition':{'StringEquals':{'aws:RequestedRegion':REGION}}}]}
    return {'id':'AWS-CD-01','status':'candidate-not-authorized-not-applied',
        'account':ACCOUNT,'region':REGION,'instance':INSTANCE,
        'provider':{'url':'https://token.actions.githubusercontent.com','clientIDList':['sts.amazonaws.com']},
        'roleName':'kinu-github-services-publisher','maxSessionDuration':3600,'requestedSessionSeconds':900,
        'trustPolicy':trust,'inlinePolicyName':'KinuFixedServiceRelease','permissions':permissions,
        'ssmDocumentName':'KinuPublishApprovedService','ssmDocumentVersion':'1',
        'ssmDocumentSha256':hashlib.sha256(canonical(DOCUMENT_BODY)).hexdigest(),
        'bootstrapActionsOnlyAfterApproval':[
            {'actions':['iam:CreateOpenIDConnectProvider'],'resource':f'arn:aws:iam::{ACCOUNT}:oidc-provider/token.actions.githubusercontent.com'},
            {'actions':['iam:CreateRole','iam:PutRolePolicy'],'resource':f'arn:aws:iam::{ACCOUNT}:role/kinu-github-services-publisher'},
            {'actions':['ssm:CreateDocument'],'resource':DOCUMENT_ARN}],
        'notGranted':['AWS-RunShellScript','iam:*','iam:PassRole','ssm:StartSession','ssm:GetParameter',
            'ssm:UpdateDocument','s3:GetObject','s3:PutObject','secretsmanager:GetSecretValue','rds:*','ec2:RunInstances'],
        'limitations':['GetCommandInvocation has no resource-level IAM restriction: known command IDs in ap-east-2 may expose other invocation output',
            'workflow claim is a name, not workflow_ref path; name can be copied by another main workflow',
            'event_name, workflow_ref and triggering_actor are controller checks, not claimed AWS IAM conditions',
            'same cd/state lock needs live host-verifiable authorization; not implemented by IAM alone',
            'no actual STS exchange, IAM simulation, document installation or service activation performed'],
        'documentationCheckedDate':'2026-11-12',
        'references':['https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_iam-condition-keys.html',
            'https://docs.aws.amazon.com/service-authorization/latest/reference/list_ssm.html',
            'https://docs.aws.amazon.com/systems-manager/latest/userguide/documents-syntax-data-elements-parameters.html']}

def main():
    new=json.loads((OUT/'aws-preparation-metadata.json').read_text())
    old=json.loads((OUT/'host-metadata.json').read_text())
    source=json.loads((OUT/'source-manifest-candidate.json').read_text())
    for path,data in [(OUT/'aws-restore-inventory.json',build_inventory(new,old,source)),
                      (HERE/'AWS-CD-01.json',policy()),(HERE/'ssm-document.json',DOCUMENT_BODY)]:
        path.write_bytes(canonical(data))
    print('Local review artifacts generated; no cloud calls or deployment.')

if __name__=='__main__':main()
