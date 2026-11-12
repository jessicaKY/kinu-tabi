"""Generate minimal reviewable overlays from archived exact sources, never edit apps."""
import ast
import difflib
import hashlib
import json
from pathlib import Path
from audit_workers import ROOT, OUT, ENTRYPOINTS
from common import need


def add_fence(source, service):
    tree = ast.parse(source)
    main = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'main')
    loops = [n for n in main.body if isinstance(n, ast.While) and isinstance(n.test, ast.Constant) and n.test.value is True]
    need(len(loops) == 1, '入口迴圈不符，禁止猜測套用')
    loop = loops[0]
    lines = source.splitlines(keepends=True)
    start, end = loop.lineno - 1, loop.end_lineno
    original = lines[start + 1:end]
    # Keep the trailing sleep outside the active-work section for prompt drain.
    sleep_lines = []
    last = loop.body[-1]
    if isinstance(last, ast.Expr) and isinstance(last.value, ast.Call) and ast.unparse(last.value.func) == 'time.sleep':
        count = last.end_lineno - last.lineno + 1
        sleep_lines, original = original[-count:], original[:-count]
    wrapped = ["    from app.cd_worker_fence import FileFence\n",
               f"    gate = FileFence.from_environment({service!r})\n", lines[start],
               "        with gate.cycle() as allowed:\n",
               "            if not allowed:\n", "                time.sleep(1)\n", "                continue\n"]
    wrapped.extend('    ' + line if line.strip() else line for line in original)
    wrapped.extend(sleep_lines)
    candidate = ''.join(lines[:start] + wrapped + lines[end:])
    ast.parse(candidate)
    return candidate


def main():
    manifest = json.loads((OUT / 'source-manifest-candidate.json').read_text())
    folder = OUT / 'worker-fence-candidate'
    folder.mkdir(exist_ok=True)
    metadata = {'mode': 'local-overlay-not-installed', 'services': {}, 'businessCodeReplaced': False}
    runtime = (Path(__file__).parent / 'worker_fence.py').read_bytes()
    for service, path in ENTRYPOINTS.items():
        expected = manifest['services'][service]['files'][path]
        sources = [OUT / 'source-blobs' / (expected + '.txt'),
                   ROOT / 'kinu-server-portability/server/source-blobs' / (expected + '.txt'),
                   ROOT / 'kinu-tabi-backend' / path]
        old = next(p.read_text() for p in sources if p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest() == expected)
        new = add_fence(old, service)
        dest = folder / service / path; dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(new)
        (dest.parent / 'cd_worker_fence.py').write_bytes(runtime)
        patch = ''.join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), fromfile='a/' + path, tofile='b/' + path))
        (folder / (service + '.patch')).write_text(patch)
        metadata['services'][service] = {'baseImageId': manifest['services'][service]['imageId'],
            'sourcePath': path, 'beforeSha256': expected, 'afterSha256': hashlib.sha256(new.encode()).hexdigest(),
            'fenceSha256': hashlib.sha256(runtime).hexdigest(), 'installed': False,
            'configurationRequired': ['protected persistent per-role directory mounted into container',
                                       'KINU_CD_FENCE_DIR', 'KINU_CD_IMAGE_ID',
                                       'initialize paused; verify then explicitly resume']}
    (folder / 'manifest.json').write_text(json.dumps(metadata, indent=2) + '\n')
    print(json.dumps({'workerOverlays': len(metadata['services']), 'installed': False}))


if __name__ == '__main__': main()
