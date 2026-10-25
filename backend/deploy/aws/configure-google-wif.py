"""Configure keyless Google prediction access for the approved KINU EC2 only.

Run locally with the existing user ADC mounted read-only. Never copies that ADC
or prints tokens. Adds dedicated resources/bindings; preserves existing policy.
Does not call a prediction endpoint or change any AWS resource.
"""
import json
from pathlib import Path
import time

import google.auth
from google.auth.transport.requests import AuthorizedSession

PROJECT = 'project-b089868a-2341-4678-b6d'
NUMBER = '231806797310'
ROLE = 'kinu-tabi-test-r2-AppRole-ehPqKcGDRsf1'
AWS_SUBJECT = 'arn:aws:sts::478815938270:assumed-role/' + ROLE + '/i-0822339ee16c1a738'
POOL = f'projects/{NUMBER}/locations/global/workloadIdentityPools/kinu-aws-test'
PROVIDER = POOL + '/providers/kinu-ec2'
SA = f'kinu-aws-tryon@{PROJECT}.iam.gserviceaccount.com'
CUSTOM = f'projects/{PROJECT}/roles/kinuTryOnPredict'


def main():
    credentials, _ = google.auth.load_credentials_from_file('/run/google-adc.json',
        scopes=['https://www.googleapis.com/auth/cloud-platform'])
    session = AuthorizedSession(credentials)

    def request(method, url, body=None, allow_missing=False):
        response = session.request(method, url, json=body, timeout=45)
        if allow_missing and response.status_code == 404:
            return None
        if not response.ok:
            error = response.json().get('error', {})
            raise RuntimeError(f'{method} {url}: {response.status_code} {error.get("status")} {error.get("message", "")[:300]}')
        return response.json()

    def wait(op, host):
        if not op or not op.get('name'):
            return
        for _ in range(45):
            if op.get('done'):
                if op.get('error'):
                    raise RuntimeError('Google operation failed: ' + str(op['error'].get('message')))
                return
            time.sleep(2)
            op = request('GET', host + '/' + op['name'])
        raise RuntimeError('Google operation still pending; inspect before retry')

    project = request('GET', f'https://cloudresourcemanager.googleapis.com/v1/projects/{PROJECT}')
    assert project['projectNumber'] == NUMBER
    for api in ('iam.googleapis.com', 'iamcredentials.googleapis.com', 'sts.googleapis.com', 'aiplatform.googleapis.com'):
        url = f'https://serviceusage.googleapis.com/v1/projects/{NUMBER}/services/{api}'
        state = request('GET', url)
        if state['state'] != 'ENABLED':
            wait(request('POST', url + ':enable', {}), 'https://serviceusage.googleapis.com/v1')
        print('API ready:', api, flush=True)

    iam = 'https://iam.googleapis.com/v1/'
    if request('GET', iam + POOL, allow_missing=True) is None:
        wait(request('POST', iam + f'projects/{NUMBER}/locations/global/workloadIdentityPools?workloadIdentityPoolId=kinu-aws-test',
             {'displayName': 'KINU AWS test prediction'}), 'https://iam.googleapis.com/v1')
    provider = request('GET', iam + PROVIDER, allow_missing=True)
    wanted = {'displayName': 'KINU dedicated Taipei EC2', 'aws': {'accountId': '478815938270'},
              'attributeMapping': {'google.subject': 'assertion.arn', 'attribute.aws_role': "assertion.arn.extract('assumed-role/{role_name}/')"},
              'attributeCondition': 'assertion.arn == ' + json.dumps(AWS_SUBJECT)}
    if provider is None:
        wait(request('POST', iam + POOL + '/providers?workloadIdentityPoolProviderId=kinu-ec2', wanted), iam.rstrip('/'))
    else:
        assert provider['attributeCondition'] == wanted['attributeCondition'], 'Existing provider restriction differs'
        assert provider['attributeMapping'] == wanted['attributeMapping'], 'Existing mapping differs'
        assert provider['aws']['accountId'] == '478815938270'

    account_path = f'projects/{PROJECT}/serviceAccounts/{SA}'
    if request('GET', iam + account_path, allow_missing=True) is None:
        request('POST', iam + f'projects/{PROJECT}/serviceAccounts',
                {'accountId': 'kinu-aws-tryon', 'serviceAccount': {'displayName': 'KINU AWS Try-On prediction only'}})
    permissions = ['aiplatform.endpoints.predict', 'serviceusage.services.use']
    custom = request('GET', iam + CUSTOM, allow_missing=True)
    if custom is None:
        request('POST', iam + f'projects/{PROJECT}/roles', {'roleId': 'kinuTryOnPredict',
                'role': {'title': 'KINU Try-On predict', 'description': 'Prediction and quota use only; no model, storage or IAM administration.',
                         'includedPermissions': permissions, 'stage': 'GA'}})
    else:
        assert set(custom['includedPermissions']) == set(permissions), 'Existing custom role differs'

    def add_binding(get_url, set_url, role, member):
        policy = request('POST', get_url, {'options': {'requestedPolicyVersion': 3}})
        bindings = policy.setdefault('bindings', [])
        binding = next((b for b in bindings if b['role'] == role and not b.get('condition')), None)
        if binding is None:
            binding = {'role': role, 'members': []}
            bindings.append(binding)
        if member not in binding['members']:
            binding['members'].append(member)
            request('POST', set_url, {'policy': policy})

    project_url = f'https://cloudresourcemanager.googleapis.com/v1/projects/{PROJECT}'
    add_binding(project_url + ':getIamPolicy', project_url + ':setIamPolicy', CUSTOM, 'serviceAccount:' + SA)
    add_binding(iam + account_path + ':getIamPolicy', iam + account_path + ':setIamPolicy',
                'roles/iam.workloadIdentityUser',
                f'principalSet://iam.googleapis.com/{POOL}/attribute.aws_role/{ROLE}')
    config = {'type': 'external_account', 'audience': '//iam.googleapis.com/' + PROVIDER,
              'subject_token_type': 'urn:ietf:params:aws:token-type:aws4_request',
              'token_url': 'https://sts.googleapis.com/v1/token',
              'service_account_impersonation_url': f'https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/{SA}:generateAccessToken',
              'credential_source': {'environment_id': 'aws1',
                 'region_url': 'http://169.254.169.254/latest/meta-data/placement/availability-zone',
                 'url': 'http://169.254.169.254/latest/meta-data/iam/security-credentials',
                 'imdsv2_session_token_url': 'http://169.254.169.254/latest/api/token',
                 'regional_cred_verification_url': 'https://sts.{region}.amazonaws.com?Action=GetCallerIdentity&Version=2011-06-15'}}
    Path('/out/google-wif.json').write_text(json.dumps(config, indent=2) + '\n')
    print(json.dumps({'configured': True, 'serviceAccount': SA, 'provider': PROVIDER,
                      'restrictedAwsSubject': AWS_SUBJECT, 'permissions': permissions,
                      'personalCredentialsUploaded': False, 'serviceAccountKeysCreated': 0,
                      'predictionCalls': 0}), flush=True)


if __name__ == '__main__':
    main()
