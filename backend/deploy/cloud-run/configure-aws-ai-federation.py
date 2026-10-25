"""Reviewable, keyless AWS→Google test AI access; apply only after explicit approval."""
import argparse
import json
from pathlib import Path
import shlex
import subprocess

PLAN=json.loads(Path(__file__).with_name('aws-ai-federation-plan.json').read_text())
project=PLAN['project'];number=PLAN['projectNumber'];pool=PLAN['pool'];provider=PLAN['provider'];sa=PLAN['googleServiceAccount']
base=['--project='+project]
location=['--location=global',*base]
role_name='projects/'+project+'/roles/'+PLAN['customProjectRole']
provider_path='projects/'+number+'/locations/global/workloadIdentityPools/'+pool+'/providers/'+provider
principal='principalSet://iam.googleapis.com/projects/'+number+'/locations/global/workloadIdentityPools/'+pool+'/attribute.aws_ec2_instance/'+PLAN['trustedAwsSession']
role_file=Path('/tmp/kinu-try-on-predict-role.json')
steps=[
 ['gcloud','services','enable',*PLAN['requiredApis'],*base],
 ['gcloud','iam','service-accounts','create','kinu-try-on-test','--display-name=KINU test AI prediction only',*base],
 ['gcloud','iam','roles','create',PLAN['customProjectRole'],'--file='+str(role_file),*base],
 ['gcloud','projects','add-iam-policy-binding',project,'--member=serviceAccount:'+sa,'--role='+role_name,'--condition=None','--quiet'],
 ['gcloud','iam','workload-identity-pools','create',pool,*location,'--display-name=KINU Taipei test EC2 only'],
 ['gcloud','iam','workload-identity-pools','providers','create-aws',provider,*location,'--workload-identity-pool='+pool,'--account-id='+PLAN['trustedAwsAccount'],
  "--attribute-mapping=google.subject=assertion.arn,attribute.aws_role=assertion.arn.extract('assumed-role/{role_name}/'),attribute.aws_ec2_instance=assertion.arn.extract('assumed-role/{role_and_session}').extract('/{session}')",'--attribute-condition='+PLAN['subjectCondition']],
 ['gcloud','iam','service-accounts','add-iam-policy-binding',sa,*base,'--member='+principal,'--role=roles/iam.workloadIdentityUser','--quiet'],
 ['gcloud','iam','workload-identity-pools','create-cred-config',provider_path,'--service-account='+sa,'--service-account-token-lifetime-seconds=900','--aws','--enable-imdsv2','--output-file=/home/jessica_ky_lin/kinu-aws-test-wif.json'],
]
p=argparse.ArgumentParser();p.add_argument('--apply',action='store_true');args=p.parse_args()
if not args.apply:
    print(json.dumps({'identity':sa,'trustedSubject':PLAN['subjectCondition'],'permissions':PLAN['permissions'],'longLivedKeys':False,'commands':[shlex.join(x) for x in steps]},ensure_ascii=False,indent=2))
else:
    role_file.write_text(json.dumps({'title':'KINU Try-On prediction only','description':'Test runtime predictions; no model, storage, IAM or database administration','stage':'GA','includedPermissions':PLAN['permissions']}))
    for command in steps:
        subprocess.run(command,check=True)
    data=json.loads(Path('/home/jessica_ky_lin/kinu-aws-test-wif.json').read_text())
    assert data['type']=='external_account' and data['audience'].endswith(provider_path)
    assert 'private_key' not in data and 'refresh_token' not in data
    print('External account config created; no private key or local Google ADC transferred.')
