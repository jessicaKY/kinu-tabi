"""Reviewable MCP-only identity setup. Default is an offline command plan.

Apply only after explicit approval of GCP-CD-01. No deployment, API enablement,
key creation, service deletion, registry upload, or billing changes.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

PROJECT = 'project-b089868a-2341-4678-b6d'
NUMBER = '231806797310'
REGION = 'asia-east1'
SERVICE = 'kinu-tabi-mcp-test'
POOL = 'kinu-github-cd'
PROVIDER = 'github'
SA_NAME = 'kinu-github-publisher'
SA = SA_NAME + '@' + PROJECT + '.iam.gserviceaccount.com'
RUNTIME = 'kinu-mcp-runtime@' + PROJECT + '.iam.gserviceaccount.com'
REPO_ID = '1410039264'
CONDITION = ("assertion.repository_owner_id == '55948621' && "
             "assertion.repository_id == '1410039264' && assertion.ref == 'refs/heads/main' && "
             "assertion.workflow_ref == 'jessicaKY/kinu-tabi/.github/workflows/services-cd.yml@refs/heads/main' && "
             "assertion.event_name == 'workflow_dispatch' && assertion.actor_id == '55948621'")
MAPPING = ('google.subject=assertion.sub,attribute.repository_id=assertion.repository_id,'
           'attribute.repository_owner_id=assertion.repository_owner_id,attribute.ref=assertion.ref,'
           'attribute.workflow_ref=assertion.workflow_ref,attribute.event_name=assertion.event_name,'
           'attribute.actor_id=assertion.actor_id')
PRINCIPAL = ('principalSet://iam.googleapis.com/projects/' + NUMBER +
             '/locations/global/workloadIdentityPools/' + POOL + '/attribute.repository_id/' + REPO_ID)

def commands():
    role = 'projects/' + PROJECT + '/roles/'
    member = '--member=serviceAccount:' + SA
    return [
        ['iam', 'service-accounts', 'create', SA_NAME, '--display-name=KINU GitHub MCP publisher'],
        ['iam', 'workload-identity-pools', 'create', POOL, '--location=global', '--display-name=KINU GitHub CD'],
        ['iam', 'workload-identity-pools', 'providers', 'create-oidc', PROVIDER,
         '--workload-identity-pool=' + POOL, '--location=global',
         '--issuer-uri=https://token.actions.githubusercontent.com',
         '--attribute-mapping=' + MAPPING, '--attribute-condition=' + CONDITION],
        ['iam', 'roles', 'create', 'kinuMcpServiceUpdater', '--title=KINU MCP existing service updater',
         '--permissions=run.services.get,run.services.update', '--stage=GA'],
        ['iam', 'roles', 'create', 'kinuMcpOperationReader', '--title=KINU MCP operation status reader',
         '--permissions=run.operations.get', '--stage=GA'],
        ['iam', 'service-accounts', 'add-iam-policy-binding', SA,
         '--role=roles/iam.workloadIdentityUser', '--member=' + PRINCIPAL],
        ['run', 'services', 'add-iam-policy-binding', SERVICE, '--region=' + REGION,
         '--role=' + role + 'kinuMcpServiceUpdater', member],
        ['projects', 'add-iam-policy-binding', PROJECT,
         '--role=' + role + 'kinuMcpOperationReader', member, '--condition=None'],
        ['iam', 'service-accounts', 'add-iam-policy-binding', RUNTIME,
         '--role=roles/iam.serviceAccountUser', member],
        ['artifacts', 'repositories', 'add-iam-policy-binding', 'kinu-mcp-test',
         '--location=' + REGION, '--role=roles/artifactregistry.reader', member],
    ]

def plan():
    return {'id': 'GCP-CD-01', 'project': PROJECT, 'service': SERVICE,
        'commands': [['gcloud', *x, '--project=' + PROJECT, '--quiet', '--format=json'] for x in commands()],
        'risk': 'Service update can change image, configuration and traffic; deployed code uses the existing runtime identity. Workflow/lock limit behavior, not field-level IAM.',
        'notGranted': ['service create/delete', 'setIamPolicy for publisher', 'registry upload',
                       'billing change', 'service account keys', 'secret value reads'],
        'newComputeStorageResources': 0, 'deployments': 0}

def run(args):
    proc = subprocess.run(['gcloud', *args, '--project=' + PROJECT, '--quiet', '--format=json'],
                          capture_output=True, text=True, timeout=90)
    if proc.returncode:
        raise RuntimeError('gcloud failed; preserve partial setup and inspect; do not rerun blindly: ' + ' '.join(args[:4]))
    return json.loads(proc.stdout or '{}')

def preflight():
    need = lambda ok, msg: None if ok else (_ for _ in ()).throw(ValueError(msg))
    project = run(['projects', 'describe', PROJECT])
    need(str(project['projectNumber']) == NUMBER, 'Project number mismatch')
    services = run(['services', 'list', '--enabled'])
    enabled = {x['config']['name'] for x in services}
    required = {'iam.googleapis.com', 'iamcredentials.googleapis.com', 'sts.googleapis.com',
                'run.googleapis.com', 'artifactregistry.googleapis.com'}
    need(required <= enabled, 'Required API missing; no automatic enablement')
    accounts = run(['iam', 'service-accounts', 'list'])
    need(all(x['email'] != SA for x in accounts), 'Publisher already exists; inspect instead of overwrite')
    need(any(x['email'] == RUNTIME for x in accounts), 'Runtime account missing')
    pools = run(['iam', 'workload-identity-pools', 'list', '--location=global'])
    need(all(not x['name'].endswith('/' + POOL) for x in pools), 'Pool already exists; inspect first')
    roles = run(['iam', 'roles', 'list'])
    need(not any(x['name'].endswith(('/kinuMcpServiceUpdater', '/kinuMcpOperationReader')) for x in roles),
         'Role already exists; inspect first')
    service = run(['run', 'services', 'describe', SERVICE, '--region=' + REGION])
    spec = service['spec']['template']['spec']
    need(spec['serviceAccountName'] == RUNTIME, 'Runtime identity changed')
    need(service['status']['latestReadyRevisionName'] == 'kinu-tabi-mcp-test-scenes203-6d659fc',
         'Service version changed; review before granting')
    # Never output environment values or authentication tokens.
    return {'projectNumber': NUMBER, 'runtimeAccount': RUNTIME,
            'revision': service['status']['latestReadyRevisionName'], 'newIdentitiesAbsent': True}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--preflight', action='store_true')
    parser.add_argument('--apply-approved-plan-sha256')
    args = parser.parse_args()
    candidate = plan()
    raw = (json.dumps(candidate, sort_keys=True, separators=(',', ':')) + '\n').encode()
    sha = hashlib.sha256(raw).hexdigest()
    if not args.preflight and not args.apply_approved_plan_sha256:
        print(json.dumps({'planSha256': sha, 'plan': candidate}, ensure_ascii=False, indent=2)); return
    if args.apply_approved_plan_sha256 and args.apply_approved_plan_sha256 != sha:
        raise ValueError('Approved plan digest mismatch')
    proof = preflight()
    if not args.apply_approved_plan_sha256:
        print(json.dumps({'preflight': proof, 'writes': 0})); return
    journal = Path('kinu-gcp-cd-01-setup-journal.jsonl')
    # A previous partial attempt must be inspected, never silently overwritten.
    with journal.open('x') as out:
        for n, command in enumerate(commands(), 1):
            out.write(json.dumps({'step': n, 'state': 'requested', 'planSha256': sha}) + '\n'); out.flush()
            run(command)
            out.write(json.dumps({'step': n, 'state': 'completed'}) + '\n'); out.flush()
    print(json.dumps({'setupCommandsCompleted': 10, 'planSha256': sha, 'deployments': 0,
                      'verificationStillRequired': True}))

if __name__ == '__main__': main()
