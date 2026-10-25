"""Guarded 1.3.5 rollback. Default is a read-only verification/plan.

Private archives/config snapshots stay outside Git. Actual service or local restore
requires --execute; cloud mutation additionally requires the shared started lock.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import re
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import tomllib
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / 'release/baselines/plugin-1.3.5.json'


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verify_public():
    data = json.loads(BASELINE.read_text())
    archive = ROOT / 'release/baselines/files/kinu-tabi-plugin-1.3.5.zip'
    assert digest(archive) == data['downloadSha256'], 'Frozen 1.3.5 download hash differs'
    assert data['serviceImage'].endswith('@sha256:5adcd7b169e03f4d1f9e24c06611489a6a138f7ca597def22473b4de0c46342f')
    return data


def verify_private(directory):
    directory = Path(directory)
    data = json.loads((directory/'private-backup-manifest.json').read_text())
    for key in ['installed', 'marketplaceSource', 'localConfigBackup', *(['serviceSnapshot'] if 'serviceSnapshot' in data else [])]:
        item = data[key]
        assert digest(directory/item['file']) == item['sha256'], key + ' backup hash differs'
    assert data['version'] == '1.3.5'
    return data


def kinu_config_only(current, baseline):
    """Restore KINU sections while preserving every unrelated config byte."""
    def sections(body):
        # TOML parses quoted dotted keys correctly; never split a header on dots.
        starts = list(re.finditer(r'^\[[^\n]+\]\s*$', body, re.M))
        result = [(None, body[:starts[0].start()] if starts else body)]
        for i, match in enumerate(starts):
            block = body[match.start(): starts[i+1].start() if i+1 < len(starts) else len(body)]
            header = match.group().strip()
            parsed = tomllib.loads(header+'\n__kinu_probe=true\n')
            keys=[]
            while isinstance(parsed, dict) and '__kinu_probe' not in parsed and len(parsed)==1:
                key, parsed = next(iter(parsed.items())); keys.append(key)
            result.append((keys, block))
        return result
    def owned(keys):
        if not keys or len(keys)<2: return False
        return ((keys[0]=='mcp_servers' and keys[1].startswith(('kinu-', 'kinu_')))
            or (keys[0]=='marketplaces' and keys[1]=='kinu-tabi-local')
            or (keys[0]=='plugins' and keys[1].startswith(('kinu-tabi@','kinu-tabi-preview@'))))
    kept = ''.join(body for keys,body in sections(current) if not owned(keys))
    restored = ''.join(body for keys,body in sections(baseline) if owned(keys)
        and not (keys[0]=='mcp_servers' and keys[1]=='kinu_tabi_preview')
        and not (keys[0]=='plugins' and keys[1].startswith('kinu-tabi-preview@')))
    output = kept.rstrip()+'\n\n'+restored
    tomllib.loads(output)
    return output


def unpack_verified(archive, destination):
    with tarfile.open(archive) as source:
        source.extractall(destination, filter='data')


def restore_tree(archive, archive_root, destination):
    destination = Path(destination).expanduser().resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        unpack_verified(archive, temp)
        restored = Path(temp)/archive_root
        assert json.loads((restored/'.codex-plugin/plugin.json').read_text())['version'] == '1.3.5'
        if destination.exists():
            stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
            destination.rename(destination.with_name(destination.name+'.before-rollback-'+stamp))
        shutil.move(str(restored), str(destination))


def started_lock(directory, owner):
    lock = json.loads((Path(directory)/'active/owner.json').read_text())
    assert lock['owner'] == owner and lock['publicationStarted'] is True, 'A matching started shared release lock is required'


def gc(*args):
    return json.loads(subprocess.check_output(['gcloud', *args, '--project=project-b089868a-2341-4678-b6d',
        '--region=asia-east1', '--format=json'], text=True))


def restore_service(options, baseline, private):
    started_lock(options.coordination_dir, options.owner)
    current = gc('run', 'services', 'describe', 'kinu-tabi-mcp-test')
    traffic = current['status']['traffic']
    assert any(x.get('revisionName') == options.expected_current_revision and x.get('percent') == 100 for x in traffic), 'Live source revision changed; stop'
    old = gc('run', 'revisions', 'describe', baseline['serviceRevision'])
    assert old['status']['imageDigest'] == baseline['serviceImage'], 'Frozen baseline image differs'
    snapshot = Path(options.private_backup)/private['serviceSnapshot']['file']
    assert digest(snapshot) == private['serviceSnapshot']['sha256'], 'Private baseline service config differs'
    saved = json.loads(snapshot.read_text())
    spec = {key: saved[key] for key in ('apiVersion','kind','metadata','spec')}
    spec['metadata'] = {key:value for key,value in saved['metadata'].items()
        if key in ('name','namespace','labels','annotations')}
    generated = {'run.googleapis.com/ingress-status','run.googleapis.com/operation-id',
        'run.googleapis.com/urls','serving.knative.dev/creator','serving.knative.dev/lastModifier'}
    spec['metadata']['annotations'] = {key:value for key,value in spec['metadata'].get('annotations',{}).items()
        if key not in generated}
    # Preserve the exported baseline runtime, account, env, scaling and auth settings.
    # A fresh template name avoids mutating an immutable existing revision.
    stamp = datetime.now(timezone.utc).strftime('%m%d%H%M%S')
    spec['spec']['template'].setdefault('metadata', {})['name'] = 'kinu-tabi-mcp-test-rb135-'+stamp
    spec['spec']['traffic'] = [{'revisionName': baseline['serviceRevision'], 'percent': 100}]
    with tempfile.TemporaryDirectory(dir=options.private_backup) as tmp:
        path = Path(tmp)/'restore-service.json'
        path.write_text(json.dumps(spec))
        path.chmod(0o600)
        subprocess.run(['gcloud','run','services','replace',str(path),'--project=project-b089868a-2341-4678-b6d',
            '--region=asia-east1','--quiet'],check=True)
    active = gc('run','services','describe','kinu-tabi-mcp-test')
    assert any(x.get('revisionName') == baseline['serviceRevision'] and x.get('percent') == 100 for x in active['status']['traffic'])
    assert active['spec']['template']['spec']['containers'][0]['image'] == baseline['serviceImage']
    request = urllib.request.Request(baseline['publicCatalogEndpoint'], data=json.dumps({
        'jsonrpc':'2.0','id':1,'method':'tools/list','params':{}}).encode(),
        headers={'Content-Type':'application/json','Accept':'application/json, text/event-stream'})
    with urllib.request.urlopen(request, timeout=30) as response:
        assert [x['name'] for x in json.load(response)['result']['tools']] == ['get_catalog_images']


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=['verify','restore-local','restore-download','restore-service'])
    p.add_argument('--private-backup', type=Path)
    p.add_argument('--installed-dir', type=Path)
    p.add_argument('--marketplace-dir', type=Path)
    p.add_argument('--config-file', type=Path)
    p.add_argument('--download-destination', type=Path)
    p.add_argument('--coordination-dir', type=Path)
    p.add_argument('--owner')
    p.add_argument('--expected-current-revision')
    p.add_argument('--execute', action='store_true')
    args = p.parse_args()
    baseline = verify_public()
    private = verify_private(args.private_backup) if args.private_backup else None
    report = {'version':'1.3.5','publicBackupVerified':True,'privateBackupsVerified':private is not None,
        'execute':args.execute,'action':args.action,'formalService':baseline['serviceRevision']}
    if not args.execute or args.action == 'verify':
        print(json.dumps(report, ensure_ascii=False)); return
    if args.action == 'restore-local':
        assert private and args.installed_dir and args.marketplace_dir and args.config_file, 'Explicit private backup, both destinations and config file required'
        current_config = args.config_file.read_text()
        restored_config = kinu_config_only(current_config,
            (args.private_backup/private['localConfigBackup']['file']).read_text())
        restore_tree(args.private_backup/private['installed']['file'], 'kinu-tabi-1.3.5', args.installed_dir)
        restore_tree(args.private_backup/private['marketplaceSource']['file'], 'kinu-tabi-codex', args.marketplace_dir)
        # Use official plugin installation to activate the restored local marketplace version.
        subprocess.run(['codex','plugin','add','kinu-tabi@kinu-tabi-local'],check=True)
        # Official installation may serialize unrelated defaults. Preserve the
        # user's other sections from before that command, and replace KINU only.
        config_backup = args.config_file.with_name(args.config_file.name+'.before-kinu-rollback-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
        config_backup.write_text(current_config); config_backup.chmod(0o600)
        args.config_file.write_text(restored_config); args.config_file.chmod(0o600)
        report['clientRestartRequired'] = True
    elif args.action == 'restore-download':
        assert args.download_destination, 'Explicit destination required; never silently replace the website'
        shutil.copy2(ROOT/'release/baselines/files/kinu-tabi-plugin-1.3.5.zip', args.download_destination)
        assert digest(args.download_destination) == baseline['downloadSha256']
    else:
        assert private and args.coordination_dir and args.owner and args.expected_current_revision
        restore_service(args, baseline, private)
    report['restored'] = True
    print(json.dumps(report, ensure_ascii=False))


if __name__ == '__main__':
    main()
