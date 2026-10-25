set -eu
aws s3 cp s3://kinu-tabi-test-artifacts-gbimmvhmq9yy/releases/KT-20261023-002-core-accepted/mcp-business-api-patch-v2.tar.gz /opt/kinu/releases/mcp-business-api-patch-v2.tar.gz --region ap-east-2 --only-show-errors
printf '%s  %s\n' b3231155363f470bea0348ed0be73880b6ed6df110b5afa18c06035fbc3a1dc0 /opt/kinu/releases/mcp-business-api-patch-v2.tar.gz | sha256sum --check
python3 - <<'PY'
from pathlib import Path,PurePosixPath
import tarfile
out=Path('/opt/kinu/releases/KT-20261023-004-mcp-business-v2')
out.mkdir(exist_ok=False)
with tarfile.open('/opt/kinu/releases/mcp-business-api-patch-v2.tar.gz','r:gz') as t:
    for m in t.getmembers():
        if PurePosixPath(m.name).is_absolute() or '..' in PurePosixPath(m.name).parts or m.issym() or m.islnk():
            raise RuntimeError('Unsafe release entry')
    t.extractall(out)
PY
python3 /opt/kinu/releases/KT-20261023-004-mcp-business-v2/enable-mcp-business-host.py
