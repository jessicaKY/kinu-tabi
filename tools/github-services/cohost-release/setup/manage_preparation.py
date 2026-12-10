"""Fixed cohost management preparation; never publishes application services.

build and emit-config are local-only. Cloud mutations require an exact --apply
fingerprint. Each issued write is journaled first and never automatically resent.
Formal deployment remains the existing owner-Run services-cd ticket/SSM path.
"""
import argparse
import ast
import base64
import gzip
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import subprocess
import sys
import tarfile
import time
from collect_final import (legacy, read_json, read_bytes, save, raw, digest, need, sha,
                           configure_local_paths, private_json_request)

REPO = Path(__file__).resolve().parents[4]
SETUP = REPO / 'tools/github-services/cohost-release/setup'
PLAN, RELEASE = 'KT-RDS-COHOST-PREP-20261211', 'KT-RDS-COHOST-20261211'
REGION, INSTANCE = 'ap-east-2', 'i-0822339ee16c1a738'
SECRET = 'arn:aws:secretsmanager:ap-east-2:478815938270:secret:AppSecret-kMHWD3UwdE6x-Xb7oQi'
BUCKET = 'kinu-tabi-test-artifacts-gbimmvhmq9yy'
RDS = 'kinu-tabi-test-r2-database-g6xb0l07oytx'
AGE_SHA = '41b072352f4561018949623c674d16ef704019b9108a9bbdbd21292efebfc94f'
ROLES = ('api', 'hold-expiry', 'payment-reconcile', 'lifecycle-worker', 'try-on-worker')
RUNTIME = {'name': 'KinuPublishApprovedService', 'version': '2', 'executionTimeoutSeconds': 900,
           'sha256': '61da3f11dea9fb7da82d16c52f0bc314fee3fa05c71d3e0abcd2ff8c130ec833'}
ASSETS = ('postgres-compose.yaml', 'postgres-hba.conf', 'postgres-init-role.sh', 'backup-local-postgres.py',
          'postgres.service', 'backup.timer', 'backup.service.template', 'daily-backup.service.template')


def aws(service, operation, body):
    allowed = {('sts', 'get-caller-identity'), ('secretsmanager', 'describe-secret'),
               ('rds', 'describe-db-instances'), ('s3api', 'put-object'), ('s3api', 'head-object'),
               ('ssm', 'send-command'), ('ssm', 'get-command-invocation')}
    need((service, operation) in allowed, 'fixed-management-operation-only')
    if service == 'secretsmanager':
        need(body == {'SecretId': SECRET}, 'fixed-secret-metadata-only')
    if service == 'rds':
        need(body == {'DBInstanceIdentifier': RDS}, 'fixed-rds-metadata-only')
    if service == 's3api':
        need(body.get('Bucket') == BUCKET and re.fullmatch(
             r'backups/cohost-staging/[0-9a-f]{64}/[0-9a-f]{64}\.tar\.gz', body.get('Key', '')),
             'fixed-private-staging-object-only')
    if operation == 'send-command':
        need(body.get('DocumentName') == 'AWS-RunShellScript' and body.get('InstanceIds') == [INSTANCE] and
             body.get('MaxConcurrency') == '1' and body.get('MaxErrors') == '0', 'fixed-admin-preparation-only')
    request = dict(body)
    endpoint = 'https://' + ('s3' if service == 's3api' else service) + '.' + REGION + '.amazonaws.com'
    command = ['aws', '--profile', 'kinu-admin', '--region', REGION, '--endpoint-url', endpoint,
               '--no-cli-pager', service, operation]
    if operation == 'put-object':
        body_path = request.pop('Body')
        content = read_bytes(body_path, limit=20_000_000)
        need(hashlib.sha256(content).hexdigest() == request.get('Metadata', {}).get('sha256'),
             'staging-file-hash-changed-before-upload')
        command += ['--body', str(body_path)]
    with private_json_request(request) as request_path:
        result = subprocess.run(command + ['--cli-input-json', 'file://' + str(request_path), '--output', 'json'],
            capture_output=True, timeout=60,
            env=dict(os.environ, AWS_MAX_ATTEMPTS='1', AWS_RETRY_MODE='standard', AWS_PAGER=''))
    need(result.returncode == 0 and len(result.stdout) <= 2_000_000,
         'management-response-unknown-retain-journal-do-not-resend')
    return json.loads(result.stdout)


def source_bytes(relative, source):
    need(sha(source, 40), 'published-source-commit-required')
    data = read_bytes(REPO / relative, private=False, limit=8_000_000)
    result = subprocess.run(['git', '-C', str(REPO), 'show', source + ':' + relative],
                            capture_output=True, timeout=20)
    need(result.returncode == 0 and result.stdout == data, 'local-source-not-exact-published-code')
    return data


def directory(path):
    path = Path(path).absolute()
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    need(not any(p.is_symlink() for p in (path, *path.parents)) and path.stat().st_uid == os.getuid() and
         not path.stat().st_mode & 0o077, 'owner-private-preparation-directory-required')
    return path


def write_bytes(path, value):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(value);stream.flush();os.fsync(stream.fileno())


def build(args, out):
    spec, _ = read_json(args.spec)
    need(set(spec) == {'sourceCommit', 'owner', 'migrationId', 'oldAppSecretVersionId', 'previousRuntime',
                      'baseline', 'postgresImageId', 'imageArchiveRecordSha256'} and
         sha(spec['sourceCommit'], 40) and sha(spec['migrationId']) and sha(spec['imageArchiveRecordSha256']) and
         set(spec['baseline']) == set(ROLES), 'incomplete-reviewed-preparation-inputs')
    source = spec['sourceCommit'];files = {}
    loader = source_bytes('tools/github-services/offline-release/host_loader.py', source)
    tree = ast.parse(loader)
    expression = next(n.value for n in tree.body if isinstance(n, ast.Assign) and
                      any(isinstance(t, ast.Name) and t.id == 'MODULES' for t in n.targets))
    need(isinstance(expression, ast.Call) and isinstance(expression.func, ast.Name) and
         expression.func.id == 'frozenset' and len(expression.args) == 1 and
         isinstance(expression.args[0], ast.Call) and expression.args[0].func.attr == 'split',
         'fixed-loader-module-expression-changed')
    modules = ast.literal_eval(expression.args[0].func.value).split()
    roots = ('offline-release', 'api-release', 'worker-release', 'cohost-release', 'aws-preparation')
    sources = {}
    for name in modules:
        candidates = [f'tools/github-services/{folder}/{name}.py' for folder in roots
                      if (REPO / f'tools/github-services/{folder}/{name}.py').is_file()]
        need(len(candidates) == 1, 'ambiguous-fixed-executor-module')
        sources[name] = source_bytes(candidates[0], source)
        files['modules/' + name + '.py'] = sources[name]
    manifest = {'version': 1, 'entrypoint': 'service_executor',
                'modules': {name: hashlib.sha256(value).hexdigest() for name, value in sources.items()}}
    files['bundle-manifest.json'] = raw(manifest);files['host_executor.py'] = loader
    for name in ('install_prepare_host.py', 'preparation_contract.py', 'prepare_host_materials.py', 'prepare_app_secret.py'):
        files[name] = source_bytes('tools/github-services/cohost-release/setup/' + name, source)
    files['lfs_transport.py'] = source_bytes('tools/github-services/offline-release/lfs_transport.py', source)
    for name in ASSETS:
        files['assets/' + name] = source_bytes('backend/deploy/aws/cohost/host-assets/' + name, source)
    files['assets/age'] = read_bytes(args.age, private=False, limit=8_000_000)
    need(hashlib.sha256(files['assets/age']).hexdigest() == AGE_SHA, 'reviewed-vendor-age-binary-required')
    files['image-candidates.json'] = read_bytes(args.image_candidates, private=False)
    images = json.loads(files['image-candidates.json'])
    need(images['release'] == RELEASE and set(images['services']) == set(ROLES) and
         all(images['services'][r]['baseImageId'] == spec['baseline'][r]['imageId'] and
             images['services'][r]['poolSupportVerified'] is True and
             images['services'][r]['dockerLoadVerified'] is True for r in ROLES),
         'actual-reviewed-image-pool-and-load-evidence-required')
    inputs = dict(spec, version=1, plan=PLAN, release=RELEASE, instance=INSTANCE, region=REGION,
        bundleSha256=digest(manifest), loaderSha256=hashlib.sha256(loader).hexdigest(),
        installerSha256=hashlib.sha256(files['install_prepare_host.py']).hexdigest(),
        lfsTransportSha256=hashlib.sha256(files['lfs_transport.py']).hexdigest(), runtimeDocument=RUNTIME,
        imageCandidatesSha256=hashlib.sha256(files['image-candidates.json']).hexdigest(),
        candidateArchive={k: images['archive'][k] for k in ('sha256', 'bytes')},
        preparationSources={n: hashlib.sha256(files[n]).hexdigest() for n in
                            ('preparation_contract.py', 'prepare_host_materials.py', 'prepare_app_secret.py')},
        assetSha256={n: hashlib.sha256(files['assets/' + n]).hexdigest() for n in (*ASSETS, 'age')})
    for name, data in files.items():
        write_bytes(out / 'payload' / name, data)
    save(out / 'inputs.json', inputs)
    return {'built': True, 'inputsSha256': digest(inputs), 'sourceCommit': source,
            'cloudWrites': 0, 'servicesChanged': False}


def rds_identity():
    rows = aws('rds', 'describe-db-instances', {'DBInstanceIdentifier': RDS})['DBInstances']
    need(len(rows) == 1 and rows[0]['DBInstanceIdentifier'] == RDS and rows[0]['DBInstanceStatus'] == 'available',
         'original-rds-not-available')
    keys = ('DBInstanceIdentifier', 'DBInstanceArn', 'DbiResourceId', 'Engine', 'EngineVersion',
            'DBInstanceClass', 'DBInstanceStatus', 'AllocatedStorage', 'StorageType', 'MultiAZ', 'Endpoint')
    return {k: rows[0].get(k) for k in keys}


def reserve(args, out, inputs):
    need(args.apply == digest(inputs), 'reviewed-input-fingerprint-required')
    remote = legacy();state, revision = remote.read_state()
    intent_path = out / 'reservation.json'
    if intent_path.exists():
        record, _ = read_json(intent_path)
        need(record['issued'] is True and state.get('active') == record['active'] and
             state['published'] == record['active']['publishedBefore'], 'unknown-reservation-do-not-resend')
    else:
        need(state.get('authority') == 'github' and state.get('enabled') is True and
             state.get('macPublisherEnabled') is False and state.get('active') is None and
             not state['published'].get('recoveryRequired') and
             remote.api('GET', 'git/ref/heads/main')['object']['sha'] == inputs['sourceCommit'],
             'fresh-single-preparation-lock-required')
        secret = aws('secretsmanager', 'describe-secret', {'SecretId': SECRET})
        need(secret['ARN'] == SECRET and not secret.get('RotationEnabled') and
             [k for k, stages in secret['VersionIdsToStages'].items() if 'AWSCURRENT' in stages] ==
             [inputs['oldAppSecretVersionId']] and
             not any('AWSPENDING' in stages for stages in secret['VersionIdsToStages'].values()),
             'source-secret-stage-drifted')
        now = int(time.time())
        active = {'phase': 'cohost-preparation', 'plan': PLAN, 'owner': inputs['owner'],
                  'migrationId': inputs['migrationId'], 'sourceCommit': inputs['sourceCommit'],
                  'inputsSha256': digest(inputs), 'publishedBefore': state['published'],
                  'createdAt': now, 'expiresAt': now + 3600}
        record = {'issued': True, 'active': active, 'rdsBefore': rds_identity()}
        save(intent_path, record);state['active'] = active
        remote.write_state(state, revision, 'Reserve reviewed cohost preparation; no service deployment')
        state, _ = remote.read_state()
        need(state['active'] == active, 'preparation-reservation-readback-unconfirmed')
    spec = {'version': 1, 'release': RELEASE, 'instance': INSTANCE, 'migrationId': inputs['migrationId'],
            'pendingVersionId': hashlib.sha256((RELEASE + ':' + inputs['migrationId']).encode()).hexdigest(),
            'oldAppSecretVersionId': inputs['oldAppSecretVersionId'], 'sourceCommit': inputs['sourceCommit'],
            'authoritySha256': digest(state), 'owner': inputs['owner'],
            'createdAt': state['active']['createdAt'], 'expiresAt': state['active']['expiresAt']}
    if (out / 'secret-spec.json').exists():
        need(read_json(out / 'secret-spec.json')[0] == spec, 'recorded-secret-spec-drifted')
    else:
        save(out / 'secret-spec.json', spec)
    return {'reserved': True, 'migrationId': inputs['migrationId'], 'inputsSha256': digest(inputs)}


def verify_reservation(out, inputs):
    remote = legacy();state, _ = remote.read_state()
    reservation, _ = read_json(out / 'reservation.json');spec, _ = read_json(out / 'secret-spec.json')
    need(state.get('active') == reservation['active'] and digest(state) == spec['authoritySha256'] and
         state['active']['inputsSha256'] == digest(inputs) and int(time.time()) < spec['expiresAt'] and
         remote.api('GET', 'git/ref/heads/main')['object']['sha'] == inputs['sourceCommit'],
         'immutable-preparation-authority-changed')
    return remote, state, spec


def pending(args, out, inputs):
    need(args.apply == digest(inputs), 'reviewed-input-fingerprint-required')
    remote, _, spec = verify_reservation(out, inputs)
    for name in ('preparation_contract.py', 'prepare_app_secret.py'):
        need(hashlib.sha256(read_bytes(out / 'payload' / name)).hexdigest() == inputs['preparationSources'][name],
             'fixed-secret-preparation-source-changed')
    sys.path.insert(0, str(out / 'payload'))
    import prepare_app_secret
    result = prepare_app_secret.prepare(spec, directory(out / 'secret'), lambda: remote.read_state()[0])
    save(out / 'secret-result.json', result)
    original, _ = read_json(out / 'secret' / (inputs['migrationId'] + '.intent.json'))
    save(out / 'preparation.intent.json', original)
    return result


def host_request(inputs, stage):
    migration = inputs['migrationId']
    script = '''import hashlib,json,os,pathlib,subprocess,tarfile
root=pathlib.Path('/opt/kinu/cd/cohost-preparation')
for p in (root.parent,*root.parent.parents):
 s=p.lstat();assert s.st_uid==0 and not p.is_symlink() and not s.st_mode&0o022
os.umask(0o077);root.mkdir(mode=0o700,exist_ok=True)
s=root.lstat();assert s.st_uid==0 and not root.is_symlink() and not s.st_mode&0o022
destination=root/MIGRATION;destination.mkdir(mode=0o700)
archive=destination/'staging.tar.gz'
r=subprocess.run(['aws','--region','ap-east-2','s3api','get-object','--bucket',BUCKET,'--key',KEY,str(archive)],capture_output=True,timeout=90,env=dict(os.environ,AWS_MAX_ATTEMPTS='1',AWS_PAGER=''))
assert r.returncode==0 and archive.stat().st_size==SIZE
assert hashlib.sha256(archive.read_bytes()).hexdigest()==SHA
with tarfile.open(archive,'r:gz') as t:
 members=t.getmembers();assert len(members)<100 and sum(x.size for x in members)<20000000
 for m in members:
  path=pathlib.PurePosixPath(m.name);assert m.isfile() and not path.is_absolute() and '..' not in path.parts
  target=destination/path;target.parent.mkdir(parents=True,mode=0o700,exist_ok=True)
  with target.open('xb') as f:f.write(t.extractfile(m).read())
installer=destination/'install_prepare_host.py'
assert hashlib.sha256(installer.read_bytes()).hexdigest()==INSTALLER
os.execv('/usr/bin/python3',['/usr/bin/python3','-I',str(installer),'--migration-id',MIGRATION])
'''
    replacements = {'MIGRATION': repr(migration), 'BUCKET': repr(BUCKET), 'KEY': repr(stage['key']),
                    'SIZE': repr(stage['bytes']), 'SHA': repr(stage['sha256']), 'INSTALLER': repr(inputs['installerSha256'])}
    for key in sorted(replacements, key=len, reverse=True):
        script = script.replace(key, replacements[key])
    wrapper = 'import base64;exec(compile(base64.b64decode(' + repr(base64.b64encode(script.encode()).decode()) + "),'fixed-cohost-preparation','exec'))"
    return {'DocumentName': 'AWS-RunShellScript', 'InstanceIds': [INSTANCE], 'MaxConcurrency': '1', 'MaxErrors': '0',
            'Comment': 'Reviewed fixed cohost runtime and private material preparation; no service restart',
            'Parameters': {'commands': ['python3 -c ' + shlex.quote(wrapper)], 'executionTimeout': ['900']},
            'TimeoutSeconds': 60, 'CloudWatchOutputConfig': {'CloudWatchOutputEnabled': False}}


def stage(args, out, inputs):
    need(args.apply == digest(inputs), 'reviewed-input-fingerprint-required')
    _, _, spec = verify_reservation(out, inputs)
    result, _ = read_json(out / 'secret-result.json')
    need(result['prepared'] is True and result['pendingVersionId'] == spec['pendingVersionId'] and
         result['awscurrentUnchanged'] is True, 'actual-pending-readback-required')
    payload = out / 'payload'
    if not (payload / 'installation.json').exists():
        save(payload / 'installation.json', {'inputs': inputs, 'intent': spec})
        save(payload / 'request.json', {'version': 1, 'intent': spec, 'postgresImageId': inputs['postgresImageId'],
            'reviewedImageCandidatesSha256': inputs['imageCandidatesSha256'], 'assetSha256': inputs['assetSha256']})
    archive = out / 'staging.tar.gz'
    module_names = json.loads(read_bytes(payload / 'bundle-manifest.json'))['modules']
    allowed = {'bundle-manifest.json', 'host_executor.py', 'install_prepare_host.py', 'preparation_contract.py',
               'prepare_host_materials.py', 'prepare_app_secret.py', 'lfs_transport.py', 'image-candidates.json',
               'installation.json', 'request.json', *(f'modules/{n}.py' for n in module_names),
               *(f'assets/{n}' for n in (*ASSETS, 'age'))}
    observed = {str(path.relative_to(payload)) for path in payload.rglob('*') if path.is_file()}
    need(observed == allowed, 'unexpected-file-in-fixed-private-staging-payload')
    if not archive.exists():
        with archive.open('xb') as stream, gzip.GzipFile(fileobj=stream, mode='wb', mtime=0) as gz:
            with tarfile.open(fileobj=gz, mode='w') as tar:
                for path in sorted(payload.rglob('*')):
                    if path.is_file():
                        data = read_bytes(path, limit=8_000_000);info = tarfile.TarInfo(str(path.relative_to(payload)))
                        info.size, info.mode, info.mtime = len(data), 0o600, 0;tar.addfile(info, io.BytesIO(data))
    data = read_bytes(archive, limit=20_000_000)
    stage_info = {'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)}
    stage_info['key'] = 'backups/cohost-staging/' + inputs['migrationId'] + '/' + stage_info['sha256'] + '.tar.gz'
    journal = out / 'stage-put-intent.json'
    if not journal.exists():
        save(journal, stage_info)
        aws('s3api', 'put-object', {'Bucket': BUCKET, 'Key': stage_info['key'], 'Body': str(archive),
            'ServerSideEncryption': 'AES256', 'IfNoneMatch': '*', 'Metadata': {'sha256': stage_info['sha256']}})
    else:
        need(read_json(journal)[0] == stage_info, 'issued-stage-write-changed')
    head = aws('s3api', 'head-object', {'Bucket': BUCKET, 'Key': stage_info['key']})
    need(head['ContentLength'] == stage_info['bytes'] and head.get('ServerSideEncryption') == 'AES256' and
         head.get('Metadata', {}).get('sha256') == stage_info['sha256'], 'issued-stage-readback-unconfirmed-no-resend')
    request = host_request(inputs, stage_info)
    need(len(raw(request)) < 64000, 'fixed-ssm-request-too-large')
    if (out / 'install-request.json').exists():
        need(read_json(out / 'install-request.json')[0] == request, 'fixed-install-request-changed')
    else:
        save(out / 'install-request.json', request)
    return {'staged': True, 'requestSha256': digest(request), 'sourceOnlyPrivateStage': True, 'hostCommandsSent': 0}


def dispatch(args, out, inputs):
    verify_reservation(out, inputs)
    request, _ = read_json(out / 'install-request.json')
    need(args.apply == digest(request), 'reviewed-fixed-install-request-fingerprint-required')
    journal = out / 'install-send-intent.json'
    if journal.exists():
        known, _ = read_json(journal)
        need(known['requestSha256'] == digest(request) and known.get('commandId'),
             'prior-send-unknown-do-not-send-again')
        return {'alreadySent': True, 'commandId': known['commandId']}
    issued = {'requestSha256': digest(request), 'issued': True};save(journal, issued)
    result = aws('ssm', 'send-command', request)['Command']
    need(result['InstanceIds'] == [INSTANCE] and result['DocumentName'] == 'AWS-RunShellScript',
         'fixed-preparation-command-response-changed')
    issued['commandId'] = result['CommandId'];save(journal, issued, replace=True)
    return {'sent': True, 'commandId': result['CommandId'], 'servicesStartedOrStopped': False}


def readback(out, inputs):
    sent, _ = read_json(out / 'install-send-intent.json')
    need(sent.get('commandId'), 'unknown-send-requires-manual-provider-inspection')
    value = aws('ssm', 'get-command-invocation', {'CommandId': sent['commandId'],
                'InstanceId': INSTANCE, 'PluginName': 'aws:runShellScript'})
    if value['Status'] in ('Pending', 'InProgress', 'Delayed'):
        return {'complete': False, 'status': value['Status'], 'commandId': sent['commandId']}
    need(value['Status'] == 'Success' and value['ResponseCode'] == 0 and not value.get('StandardErrorContent'),
         'fixed-preparation-failed-retain-original-command')
    envelope = json.loads(value['StandardOutputContent'])
    need(envelope.get('prepared') is True, 'host-preparation-not-complete')
    compressed = base64.b64decode(envelope['receiptGzipBase64'], validate=True)
    with gzip.GzipFile(fileobj=io.BytesIO(compressed)) as stream:
        data = stream.read(200001)
    need(len(data) <= 200000 and hashlib.sha256(data).hexdigest() == envelope['receiptSha256'], 'host-receipt-truncated-or-changed')
    result = json.loads(data)
    need(result['planSha256'] == digest(inputs) and result['migrationId'] == inputs['migrationId'] and
         result['bundleSha256'] == inputs['bundleSha256'] and result['loaderSha256'] == inputs['loaderSha256'] and
         result['servicesUnchanged'] is True and result['executorEnabled'] is True and
         result['imagesLoaded'] is True and result['privateKeyExported'] is False and result['deployed'] is False and
         result['preparation']['baseline'] == inputs['baseline'], 'actual-installation-proof-mismatch')
    need(digest(result['packageManifest']) == result['packageSha256'] and
         result['packageManifest']['appSecretVersionId'] == inputs['oldAppSecretVersionId'] and
         result['packageManifest']['postgresImageId'] == inputs['postgresImageId'],
         'private-package-manifest-not-bound-to-original-intent')
    if (out / 'host-result.json').exists():
        need(read_json(out / 'host-result.json')[0] == result, 'recorded-host-result-changed')
    else:
        save(out / 'host-result.json', result)
    if (out / 'package-manifest.json').exists():
        need(read_json(out / 'package-manifest.json')[0] == result['packageManifest'], 'saved-private-package-manifest-changed')
    else:
        save(out / 'package-manifest.json', result['packageManifest'])
    return {'complete': True, 'resultSha256': digest(result), 'commandId': sent['commandId']}


def record(args, out, inputs):
    proof = readback(out, inputs)
    need(proof['complete'] is True and args.apply == proof['resultSha256'], 'actual-host-result-approval-required')
    result, _ = read_json(out / 'host-result.json');reservation, _ = read_json(out / 'reservation.json')
    need(rds_identity() == reservation['rdsBefore'], 'original-rds-identity-or-settings-changed')
    remote = legacy();state, revision = remote.read_state()
    summary = {k: result[k] for k in ('plan', 'planSha256', 'bundleSha256', 'loaderSha256', 'runtimeDocument',
               'packageSha256', 'images', 'imagesLoaded', 'executorEnabled', 'servicesUnchanged', 'privateKeyExported')}
    summary['rdsUnchanged'] = True
    record_value = {'inputsSha256': digest(inputs), 'hostResultSha256': digest(result),
                    'commandId': proof['commandId'], 'sourceCommit': inputs['sourceCommit'],
                    'packageSha256': result['packageSha256'], 'pendingVersionId': result['preparation']['target']['appSecretVersionId']}
    journal = out / 'record-prerequisite-intent.json'
    if journal.exists():
        need(state.get('cohostPreparations', {}).get(inputs['migrationId']) == record_value and
             state.get('servicePrerequisites', {}).get(PLAN) == summary, 'issued-prerequisite-record-unconfirmed-no-resend')
        return {'recorded': True, 'sharedPreparationReleased': state.get('active') is None}
    verify_reservation(out, inputs)
    save(journal, record_value)
    state.setdefault('servicePrerequisites', {})[PLAN] = summary
    state.setdefault('cohostPreparations', {})[inputs['migrationId']] = record_value
    state['active'] = None
    remote.write_state(state, revision, 'Record verified cohost preparation; services unchanged, no deployment')
    state, _ = remote.read_state()
    need(state.get('active') is None and state['cohostPreparations'][inputs['migrationId']] == record_value and
         state['servicePrerequisites'][PLAN] == summary, 'prerequisite-record-readback-unconfirmed')
    return {'recorded': True, 'sharedPreparationReleased': True, 'deploymentPerformed': False}


def emit_config(args, out, inputs):
    result, _ = read_json(out / 'host-result.json');archives, _ = read_json(args.archives)
    need(set(archives) == {'previous', 'candidate'}, 'reviewed-exact-archive-pins-required')
    prepared = result['preparation']
    collector = source_bytes('tools/github-services/cohost-release/setup/collect_final.py', inputs['sourceCommit'])
    p = {'version': 1, 'sourceCommit': inputs['sourceCommit'], 'createdAt': 0, 'expiresAt': 1,
         'instance': INSTANCE, 'region': REGION, 'sourceDatabase': RDS, 'schema': '0019_image_edits',
         'baseline': prepared['baseline'], 'target': prepared['target'], 'package': prepared['package'],
         'maintenanceApproved': True, 'preservePendingRecords': True}
    host = {k: result[k] for k in ('plan', 'planSha256', 'bundleSha256', 'loaderSha256', 'runtimeDocument', 'packageSha256')}
    value = {'releaseType': 'cohost', 'frontendSource': 'published-before', 'cohostPlan': p,
             'hostRuntime': host, 'archives': archives, 'finalCollectorSha256': hashlib.sha256(collector).hexdigest()}
    save(out / 'cohost-release-profile.json', value)
    return {'configPrepared': True, 'configSha256': digest(value), 'sourceCommitSetByFormalRunner': True,
            'formalTicketCreated': False, 'deploymentPerformed': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('build', 'reserve', 'pending', 'stage', 'dispatch-install', 'readback', 'record', 'emit-config'))
    parser.add_argument('--directory', type=Path, required=True)
    parser.add_argument('--local-ops-root', type=Path, required=True)
    parser.add_argument('--spec', type=Path);parser.add_argument('--image-candidates', type=Path)
    parser.add_argument('--age', type=Path);parser.add_argument('--archives', type=Path)
    parser.add_argument('--apply')
    args = parser.parse_args();os.umask(0o077);sys.dont_write_bytecode = True
    configure_local_paths(args.local_ops_root)
    try:
        out = directory(args.directory)
        if args.action == 'build':
            result = build(args, out)
        else:
            inputs, _ = read_json(out / 'inputs.json')
            actions = {'reserve': reserve, 'pending': pending, 'stage': stage, 'dispatch-install': dispatch,
                       'record': record, 'emit-config': emit_config}
            result = readback(out, inputs) if args.action == 'readback' else actions[args.action](args, out, inputs)
    except Exception as error:
        print(json.dumps({'completed': False, 'failureType': type(error).__name__,
                          'automaticRetry': False, 'retainOriginalPreparation': True}));return 1
    print(json.dumps(result, sort_keys=True));return 0


if __name__ == '__main__':
    raise SystemExit(main())
