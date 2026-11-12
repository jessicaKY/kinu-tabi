"""Run in existing AWS CloudShell: read only metadata, never dump/photo contents."""
import base64
import boto3
from datetime import datetime,timezone
import json
import zlib

BUCKET='kinu-tabi-test-artifacts-gbimmvhmq9yy'
command='63c597a1-f794-40e2-82af-d4380a18de3e'
s=boto3.client('ssm',region_name='ap-east-2')
r=s.get_command_invocation(CommandId=command,InstanceId='i-0822339ee16c1a738')
assert r['Status']=='Success' and r['ResponseCode']==0, 'Host metadata command not successful'
raw=r['StandardOutputContent']; marker='KINU_AWS_PREP_HOST:'
host=json.loads(raw[raw.index(marker)+len(marker):].strip())
s3=boto3.client('s3',region_name='ap-east-2')
objects=[]
for page in s3.get_paginator('list_objects_v2').paginate(Bucket=BUCKET,Prefix='backups/'):
    objects += [{'key':o['Key'],'bytes':o['Size'],'lastModifiedUTC':o['LastModified'].isoformat()} for o in page.get('Contents',[])]
manifests=sorted([o for o in objects if o['key'].endswith('.manifest.json')],key=lambda o:o['lastModifiedUTC'])
assert manifests,'No backup manifest found'
latest=manifests[-1]
obj=s3.get_object(Bucket=BUCKET,Key=latest['key'])
assert obj['ContentLength']<10000
manifest=json.loads(obj['Body'].read(10001))
# Backup manifest only has non-secret timestamps, sizes and hashes; filter nevertheless.
safe={k:manifest[k] for k in ('createdAtUTC','retentionDays','latestDeletionJournalsRequired',
    'restoreOnlyToNewUnservedDatabaseAndMediaDirectory','files')}
paired=[]
for filename,expected in safe['files'].items():
    assert '/' not in filename and filename.startswith('kinu-test-')
    item=s3.head_object(Bucket=BUCKET,Key='backups/'+filename)
    paired.append({'key':'backups/'+filename,'bytes':item['ContentLength'],
        'expectedBytes':expected['bytes'],'expectedSha256':expected['sha256'],
        'serverSideEncryption':item.get('ServerSideEncryption'),'lastModifiedUTC':item['LastModified'].isoformat(),
        'versionId':item.get('VersionId'),'contentDownloaded':False,'sha256Verified':False})
journals=[]
for page in s3.get_paginator('list_objects_v2').paginate(Bucket=BUCKET,Prefix='deletion-journal/'):
    for o in page.get('Contents',[]):
        journals.append({'key':o['Key'],'bytes':o['Size'],'lastModifiedUTC':o['LastModified'].isoformat()})
result={'observedAtUTC':datetime.now(timezone.utc).isoformat(),'commandId':command,'host':host,
    'bucket':BUCKET,'backupObjects':len(objects),'backupBytes':sum(x['bytes'] for x in objects),
    'latestManifest':latest,'manifest':safe,'pairedObjects':paired,'deletionJournalMetadata':journals,
    'versioning':s3.get_bucket_versioning(Bucket=BUCKET).get('Status','NotEnabled'),
    'lifecycle':s3.get_bucket_lifecycle_configuration(Bucket=BUCKET)['Rules'],
    'privateDataDownloaded':False,'restorePerformed':False,'newPaidResources':0}
print('KINU_AWS_METADATA_B64:'+base64.b64encode(zlib.compress(json.dumps(result,separators=(',',':')).encode(),9)).decode()+':END')
