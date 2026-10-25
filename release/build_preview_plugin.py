"""Reproducible, credential-free preview ZIP; never modifies production download."""
from pathlib import Path
import hashlib
import json
import re
import zipfile
ROOT=Path(__file__).resolve().parents[1]
PLUGIN=ROOT/'plugins/kinu-tabi-preview'
OUT=ROOT/'artifacts/kinu-tabi-preview-2.0.0-rc.1.zip'

def build():
    assert json.loads((PLUGIN/'.codex-plugin/plugin.json').read_text())['version']=='2.0.0-rc.1'
    OUT.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(OUT,'w',zipfile.ZIP_DEFLATED) as archive:
        for source in sorted(PLUGIN.rglob('*')):
            if not source.is_file(): continue
            body=source.read_bytes()
            assert not re.search(rb'ktm_[A-Za-z0-9_-]{43}|Bearer ',body), 'No member credential may ship'
            info=zipfile.ZipInfo('kinu-tabi-preview/'+str(source.relative_to(PLUGIN)), date_time=(2026,10,25,0,0,0))
            info.compress_type=zipfile.ZIP_DEFLATED
            archive.writestr(info,body)
    print(json.dumps({'version':'2.0.0-rc.1','path':str(OUT),'sha256':hashlib.sha256(OUT.read_bytes()).hexdigest()}))

if __name__=='__main__': build()
