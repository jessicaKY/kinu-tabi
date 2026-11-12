"""Read-only Docker-save integrity inspection. Never extracts, loads, runs or uploads.

Automated findings are NOT a sensitive-layer clearance. Human review is required
even when no pattern matches; deleted content remains present in earlier layers.
Supports uncompressed Docker-save archives with manifest.json; other formats stop.
"""
import hashlib
import io
import json
from pathlib import PurePosixPath, Path
import re
import tarfile
from release_plan import need, image_id, full_sha

LIMIT=4*1024**3
PATTERN=re.compile(rb'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|'
    rb'AKIA[0-9A-Z]{16}|"private_key"\s*:|'
    rb'(?:password|secret|api_key|access_token)\s*[=:]\s*["\']?[^\s"\']{8,}',re.I)

def sha_file(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for part in iter(lambda:f.read(1024*1024),b''):h.update(part)
    return h.hexdigest()

def safe_name(name):
    p=PurePosixPath(name)
    return name and not p.is_absolute() and '..' not in p.parts and '\\' not in name

def inspect_archive(path,expected):
    need(image_id(expected['imageId']),'缺少固定映像ID')
    need(Path(path).is_file() and not Path(path).is_symlink() and Path(path).stat().st_size<=LIMIT,'封存大小或型態不符')
    findings=[]
    def finding(kind,name):
        # Never emit matching bytes, values or private filenames.
        findings.append({'kind':kind,'pathSha256':hashlib.sha256(name.encode()).hexdigest()})
    with tarfile.open(path,'r:') as outer:
        members=outer.getmembers();names=[m.name for m in members]
        need(len(names)==len(set(names)) and len(names)<100000,'重複或過多封存項目')
        need(all(safe_name(m.name) and (m.isfile() or m.isdir()) for m in members),'外層路徑或連結不安全')
        def small(name):
            m=outer.getmember(name);need(m.isfile() and m.size<4*1024**2,'metadata過大或型態不符')
            return outer.extractfile(m).read()
        manifests=json.loads(small('manifest.json'))
        need(len(manifests)==1,'每份封存限定一個映像')
        item=manifests[0];raw=small(item['Config'])
        need('sha256:'+hashlib.sha256(raw).hexdigest()==expected['imageId'],'映像設定hash不符')
        config=json.loads(raw)
        need(config['architecture']=='arm64' and config['os']=='linux','平台不符')
        diffs=config['rootfs']['diff_ids']
        need(diffs==expected['layers'] and len(diffs)==len(item['Layers']),'映像層順序不符')
        if PATTERN.search(raw):finding('config-or-history-pattern',item['Config'])
        for entry in config.get('config',{}).get('Env',[]):
            key,_,value=entry.partition('=')
            if re.search('secret|password|token|credential',key,re.I) and value:
                finding('embedded-environment-value',key)
        total=0
        for name,want in zip(item['Layers'],diffs):
            member=outer.getmember(name);need(member.isfile(),'映像層不是一般檔案')
            total+=member.size;need(total<=LIMIT,'映像層超過檢查容量')
            stream=outer.extractfile(member);h=hashlib.sha256()
            for chunk in iter(lambda:stream.read(1024*1024),b''):h.update(chunk)
            need('sha256:'+h.hexdigest()==want,'映像層內容hash不符')
            with tarfile.open(fileobj=outer.extractfile(member),mode='r|') as layer:
                count=0;expanded=0
                for f in layer:
                    count+=1;expanded+=f.size
                    need(count<1000000 and expanded<=LIMIT,'層內容超過檢查容量')
                    need(safe_name(f.name),'層路徑不安全')
                    if f.issym() or f.islnk():
                        if not safe_name(f.linkname):finding('link-requires-review',f.name)
                    elif not (f.isfile() or f.isdir()):finding('special-file',f.name)
                    if re.search(r'(^|/)(\.env(?:\..*)?|credentials|id_rsa|id_ed25519)$',f.name,re.I):
                        finding('sensitive-filename',f.name)
                    if f.isfile():
                        src=layer.extractfile(f);tail=b'';matched=False
                        for chunk in iter(lambda:src.read(1024*1024),b''):
                            if not matched and PATTERN.search(tail+chunk):
                                finding('content-pattern',f.name);matched=True
                            tail=chunk[-256:]
    return {'imageId':expected['imageId'],'archiveSha256':sha_file(path),
        'bytes':Path(path).stat().st_size,'layersVerified':len(diffs),'integrityVerified':True,
        'findings':findings,'sensitiveLayerReviewPassed':False,'offHostVerified':False,
        'restoreLoadVerified':False,'productionReady':False}

def save_preview(service,inventory):
    need(service in inventory['services'],'未知服務')
    item=inventory['services'][service];need(image_id(item['imageId']),'映像ID不符')
    return {'command':['docker','image','save','--output',service+'.docker.tar',item['imageId']],
        'executed':False,'requiresApproval':'host archive creation, capacity, transfer destination and cost',
        'registryDigest':None,'imageIdIsNotRegistryDigest':True}

def load_preview(report,archive_path):
    need(report['integrityVerified'] is True and full_sha(report['archiveSha256']),'封存尚未校驗')
    need(report['sensitiveLayerReviewPassed'] is True and report['offHostVerified'] is True,'尚未人工審查及離機核對')
    need(Path(archive_path).is_absolute(),'須指定隔離機器上的完整檔案路徑')
    return {'command':['docker','image','load','--input',str(archive_path)],'executed':False,
        'prerequisites':['new isolated daemon; no production socket, credentials, mounts or routing',
            'rehash archive after transfer; arm64 Linux daemon; enough disk; approval'],
        'afterLoad':['inspect exact image ID, linux/arm64 and ordered RootFS layers',
            'load does not execute containers; any run requires separate isolated plan'],
        'startsContainer':False,'restoreLoadVerified':False}

def verify_loaded_metadata(inspected,expected):
    """Validate a separately obtained isolated-daemon inspect result; no Docker call.

    A matching JSON file alone does not establish where/when it was collected.
    Preserve daemon identity and collection evidence separately before certifying a drill.
    """
    need(len(inspected)==1,'載入證據只能含指定映像')
    item=inspected[0]
    need(item['Id']==expected['imageId'] and item['Architecture']=='arm64' and item['Os']=='linux'
         and item['RootFS']['Layers']==expected['layers'],'載入後映像或平台／層不符')
    return {'imageMetadataMatched':True,'imageId':item['Id'],'isolatedDaemonProven':False,
            'restoreDrillComplete':False}

def verify_backup_pair(directory,manifest):
    """Read-only hashes of already authorized local files. No download or DB restore."""
    root=Path(directory).resolve();files=manifest['files']
    need(len(files)==2 and sum(n.endswith('.dump') for n in files)==1 and
         sum(n.endswith('.media.tar.gz') for n in files)==1,'必須是一份dump與media配對')
    stems={n.removesuffix('.dump').removesuffix('.media.tar.gz') for n in files}
    need(len(stems)==1,'備份時間名稱不配對')
    for name,expected in files.items():
        need(safe_name(name) and '/' not in name and name.startswith('kinu-test-'),'備份檔名不符')
        path=root/name
        need(not path.is_symlink() and path.is_file() and path.resolve().parent==root,'備份不是受控一般檔案')
        need(path.stat().st_size==expected['bytes'] and full_sha(expected['sha256']) and
             sha_file(path)==expected['sha256'],'備份內容大小或hash不符')
    return {'pairContentHashesVerified':True,'files':len(files),'databaseRestored':False,
            'mediaRestored':False,'deletionJournalReplayed':False,'consistencyVerified':False}

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('archive');p.add_argument('expected_json');a=p.parse_args()
    print(json.dumps(inspect_archive(a.archive,json.loads(Path(a.expected_json).read_text())),sort_keys=True))
