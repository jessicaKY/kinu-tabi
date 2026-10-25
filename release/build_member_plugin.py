"""Build the credential-free KINU TABI 2.0.2 client package deterministically."""
from pathlib import Path
import hashlib,json,re,zipfile
ROOT=Path(__file__).resolve().parents[1]
PLUGIN=ROOT/'plugins/kinu-tabi'
DISTRIBUTION=ROOT/'plugin-distribution'
TARGET=ROOT/'react/public/assets/kinu-tabi-plugin.zip'

def build():
    files={}
    for source in (PLUGIN/'skills').rglob('*'):
        if source.is_file() and '__pycache__' not in source.parts:
            files[str(source.relative_to(PLUGIN))]=source.read_bytes()
    files['.codex-plugin/plugin.json']=(PLUGIN/'.codex-plugin/plugin.json').read_bytes()
    for name in ['README.md','AGENTS.md','.agents/plugins/marketplace.json','.codex/config.toml']:
        files[name]=(DISTRIBUTION/name).read_bytes()
    for source in (DISTRIBUTION/'scripts').glob('*.py'):
        files['scripts/'+source.name]=source.read_bytes()
    config=json.loads((PLUGIN/'.mcp.json').read_text())
    config['mcpServers']['kinu-tabi-catalog']={'type':'http','url':'https://kinu-tabi-mcp-test-231806797310.asia-east1.run.app/catalog/mcp'}
    files['mcp.json']=(json.dumps(config,ensure_ascii=False,indent=2)+'\n').encode()
    assert json.loads(files['.codex-plugin/plugin.json'])['version']=='2.0.2'
    for name,body in files.items():
        assert not re.search(rb'ktm_[A-Za-z0-9_-]{43}',body),'Credential detected in '+name
    with zipfile.ZipFile(TARGET,'w',zipfile.ZIP_DEFLATED)as archive:
        for name,body in sorted(files.items()):
            item=zipfile.ZipInfo('kinu-tabi-codex/'+name,date_time=(2026,10,25,0,0,0));item.compress_type=zipfile.ZIP_DEFLATED;archive.writestr(item,body)
    print(json.dumps({'clientVersion':'2.0.2','serviceVersion':'2.0.0','files':len(files),'sha256':hashlib.sha256(TARGET.read_bytes()).hexdigest()}))
if __name__=='__main__':build()
