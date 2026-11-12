"""Fixed Git context, OCI integrity/sensitive-layer review, copy request previews.

Only Git object reads and local archive writes/reads are executable here. No Docker,
registry, cloud, restore or upload command is executed. Secret pattern checks cannot
replace human review; intact archives are not proof of runnable restoration.
"""
import gzip
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import tarfile
from common import need, sha
from evidence_store import canonical
from mcp_plan import IMAGE_PREFIX

LIMIT = 4 * 1024**3
MANIFEST = 'application/vnd.oci.image.manifest.v1+json'
CONFIG = 'application/vnd.oci.image.config.v1+json'
LAYER = 'application/vnd.oci.image.layer.v1.tar'
REQUIRED = {'backend/app/outfit_picker.py', 'backend/app/outfit_picker.html', 'backend/app/mcp_server.py'}
PATTERN = re.compile(rb'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|AKIA[0-9A-Z]{16}|"private_key"\s*:', re.I)


def hash_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b''): h.update(chunk)
    return h.hexdigest()


def context_from_git(repo, commit, destination):
    need(sha(commit, 40), '只接受固定commit')
    def git(*args):
        p = subprocess.run(['git', '-C', str(repo), *args], check=True, capture_output=True, timeout=30)
        return p.stdout
    need(git('rev-parse', commit + '^{commit}').decode().strip() == commit, '來源commit不符')
    entries = git('ls-tree', '-rz', '--full-tree', commit, 'mcp-preview', *sorted(REQUIRED)).split(b'\0')
    files = {}
    for entry in filter(None, entries):
        metadata, path = entry.split(b'\t', 1); mode, kind, obj = metadata.split()
        name = path.decode()
        need(mode == b'100644' and kind == b'blob' and ('..' not in PurePosixPath(name).parts), '不接受連結或特殊檔案')
        need(name in REQUIRED or re.fullmatch(r'mcp-preview/[A-Za-z0-9_.-]+', name), '來源超出限定目錄')
        need(not re.search(r'(^|/)(\.env|credentials|id_rsa)', name), '建置內容含敏感路徑')
        raw = git('cat-file', 'blob', obj.decode())
        need(len(raw) < 2_000_000 and not PATTERN.search(raw), '來源過大或含敏感模式，需先審查')
        files[name] = raw
    need(REQUIRED <= set(files) and 'mcp-preview/Dockerfile.production' in files, '建置來源不完整')
    dockerfile = files['mcp-preview/Dockerfile.production'].decode()
    base = dockerfile.splitlines()[0].removeprefix('FROM ')
    need(base.startswith(IMAGE_PREFIX) and sha(base[len(IMAGE_PREFIX):]), '基底映像必須固定digest')
    # Only reviewed instructions; no arbitrary RUN, ADD, mounts or secret arguments.
    expected = ('WORKDIR /app', 'COPY backend/app/outfit_picker.py backend/app/outfit_picker.html ./app/',
                'COPY backend/app/mcp_server.py ./app/mcp_server.py', 'COPY mcp-preview/ ./mcp-preview/',
                'ENV PYTHONPATH=/app PORT=8001 PYTHONUNBUFFERED=1',
                'CMD ["python", "/app/mcp-preview/production_server.py"]')
    need(tuple(dockerfile.splitlines()[1:]) == expected, 'Dockerfile超出本次審閱建置流程')
    destination = Path(destination)
    with destination.open('xb') as output:
        with tarfile.open(fileobj=output, mode='w') as tar:
            for name, raw in sorted(files.items()):
                info = tarfile.TarInfo(name); info.size = len(raw); info.mode = 0o644
                info.mtime = 0; info.uid = info.gid = 0
                tar.addfile(info, io.BytesIO(raw))
    return {'sourceCommit': commit, 'baseImage': base, 'platform': 'linux/amd64',
            'contextSha256': hash_file(destination), 'contextBytes': destination.stat().st_size,
            'files': {name: hashlib.sha256(raw).hexdigest() for name, raw in sorted(files.items())},
            'built': False, 'uploaded': False}


def build_preview(context, directory):
    need(sha(context['sourceCommit'], 40) and sha(context['contextSha256']), '來源證據不符')
    root = Path(directory)
    need(root.is_absolute() and ',' not in str(root), '建置輸出路徑不符')
    return {'argv': ['docker', 'buildx', 'build', '--file', 'mcp-preview/Dockerfile.production',
                     '--platform', 'linux/amd64', '--network', 'none', '--provenance=false', '--sbom=false',
                     '--metadata-file', str(root / 'build-metadata.json'),
                     '--output', 'type=oci,compression=gzip,dest=' + str(root / 'mcp.oci.tar'), '-'],
            'stdin': 'verified-context.tar', 'contextSha256': context['contextSha256'],
            'executed': False, 'requires': ['reviewed builder version and existing builder identity',
            'registry read login for pinned base image', 'capacity and quota check'],
            'createsBuilder': False, 'pushesImage': False}


class BoundedReader:
    def __init__(self, stream): self.stream, self.size, self.hash = stream, 0, hashlib.sha256()
    def read(self, size=-1):
        need(size >= 0, '不允許無界讀取')
        chunk = self.stream.read(size); self.size += len(chunk)
        need(self.size <= LIMIT, '解壓內容超過容量')
        self.hash.update(chunk)
        return chunk


def inspect_oci(path):
    path = Path(path)
    need(path.is_file() and not path.is_symlink() and path.stat().st_size <= LIMIT, '封存檔不符')
    findings, used = [], set()
    with tarfile.open(path, 'r:') as tar:
        members = {}
        for member in tar:
            name = member.name.removeprefix('./').rstrip('/')
            need(name and not PurePosixPath(name).is_absolute() and '..' not in PurePosixPath(name).parts and
                 '\\' not in name and name not in members and (member.isfile() or member.isdir()), '封存路徑或連結不符')
            members[name] = member
        def raw(name, maximum=4_000_000):
            m = members[name]; need(m.isfile() and m.size <= maximum, 'metadata過大')
            used.add(name)
            return tar.extractfile(m).read()
        need(json.loads(raw('oci-layout'))['imageLayoutVersion'] == '1.0.0', 'OCI layout不符')
        index = json.loads(raw('index.json'))
        need(index['schemaVersion'] == 2 and len(index['manifests']) == 1, '只接受單一平台manifest，不接受額外attestation')
        def verify_descriptor(d, media):
            need(d['mediaType'] in media and d['digest'].startswith('sha256:') and sha(d['digest'][7:]) and
                 type(d['size']) is int and 0 < d['size'] <= LIMIT, 'descriptor不符')
            name = 'blobs/sha256/' + d['digest'][7:]
            m = members[name]; need(m.isfile() and m.size == d['size'], 'blob大小不符')
            h = hashlib.sha256()
            with tar.extractfile(m) as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b''): h.update(chunk)
            need('sha256:' + h.hexdigest() == d['digest'], 'blob內容已變')
            used.add(name)
            return name
        descriptor = index['manifests'][0]
        manifest_name = verify_descriptor(descriptor, {MANIFEST})
        manifest = json.loads(raw(manifest_name))
        need(manifest['schemaVersion'] == 2 and manifest['mediaType'] == MANIFEST, '映像manifest不符')
        config_raw = raw(verify_descriptor(manifest['config'], {CONFIG})); config = json.loads(config_raw)
        need(config['architecture'] == 'amd64' and config['os'] == 'linux', 'Cloud Run候選須linux/amd64')
        diffs = config['rootfs']['diff_ids']
        need(config['rootfs']['type'] == 'layers' and len(diffs) == len(manifest['layers']), '層數不符')
        if PATTERN.search(config_raw): findings.append({'kind': 'config-sensitive-pattern'})
        for env in config.get('config', {}).get('Env', []):
            key, _, value = env.partition('=')
            if value and re.search('secret|password|token|credential', key, re.I):
                findings.append({'kind': 'embedded-secret-env', 'pathSha256': hashlib.sha256(key.encode()).hexdigest()})
        for d, diff in zip(manifest['layers'], diffs):
            name = verify_descriptor(d, {LAYER, LAYER + '+gzip'})
            with tar.extractfile(members[name]) as compressed:
                decoded = gzip.GzipFile(fileobj=compressed) if d['mediaType'].endswith('+gzip') else compressed
                stream = BoundedReader(decoded)
                with tarfile.open(fileobj=stream, mode='r|') as layer:
                    count = 0
                    for member in layer:
                        count += 1; need(count <= 1_000_000, '映像層項目過多')
                        p = PurePosixPath(member.name)
                        need(not p.is_absolute() and '..' not in p.parts and '\\' not in member.name, '映像層含不安全路徑')
                        flagged = bool(re.search(r'(^|/)(\.env(?:\..*)?|credentials|id_rsa|id_ed25519)$', member.name))
                        if member.isfile():
                            src, tail = layer.extractfile(member), b''
                            for chunk in iter(lambda: src.read(1024 * 1024), b''):
                                flagged = flagged or bool(PATTERN.search(tail + chunk)); tail = chunk[-256:]
                        elif not member.isdir(): flagged = True
                        if flagged:
                            findings.append({'kind': 'layer-review-required', 'pathSha256': hashlib.sha256(member.name.encode()).hexdigest()})
                while stream.read(1024 * 1024): pass
                need('sha256:' + stream.hash.hexdigest() == diff, '解壓層diff_id不符')
        need(all(name in used for name, member in members.items() if member.isfile()), '封存含未檢查的多餘內容')
    return {'archiveSha256': hash_file(path), 'manifestDigest': descriptor['digest'],
            'configDigest': manifest['config']['digest'], 'platform': 'linux/amd64',
            'layersVerified': len(diffs), 'integrityVerified': True, 'findings': findings,
            'sensitiveReviewPassed': False, 'restoreVerified': False, 'offHostVerified': False}


def copy_preview(report, source_commit, archive_path, review):
    need(sha(source_commit, 40) and Path(archive_path).is_absolute(), '來源或封存路徑不符')
    path = Path(archive_path)
    need(path.is_file() and not path.is_symlink() and ':' not in str(path) and
         hash_file(path) == report['archiveSha256'], '待複製封存已改變或路徑不符')
    need(report['integrityVerified'] is True and review == {'archiveSha256': report['archiveSha256'],
          'sensitiveReviewPassed': True, 'destinationApproved': True, 'quotaApproved': True}, '尚未審查映像／目的地／額度')
    destination = IMAGE_PREFIX.split('@')[0] + ':sha-' + source_commit
    return {'argv': ['skopeo', 'copy', '--preserve-digests', 'oci-archive:' + str(archive_path), 'docker://' + destination],
            'expectedManifestDigest': report['manifestDigest'], 'destination': destination,
            'executed': False, 'requires': 'separately approved registry write identity',
            'rebuildRequired': False}


def verify_remote_manifest(report, raw_manifest):
    need('sha256:' + hashlib.sha256(raw_manifest).hexdigest() == report['manifestDigest'], '上傳後manifest改變')
    return {'manifestMatched': True, 'restoreVerified': False, 'layerRetrievalStillRequired': True}
