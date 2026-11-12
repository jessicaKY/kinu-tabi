"""Read archived entrypoints by verified SHA only; never import or run app code.

Run locally: python3 -B ops/cd-services/offline-release/audit_workers.py
The output is inherited source evidence, not a current production observation.
"""
import ast
import hashlib
import json
from pathlib import Path
from common import need

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / 'output/cd-services-20261112'
ENTRYPOINTS = {'hold-expiry': 'app/expire_holds.py', 'payment-reconcile': 'app/reconcile_payments.py',
              'lifecycle-worker': 'app/lifecycle_worker.py', 'try-on-worker': 'app/try_on_worker.py'}


def main():
    manifest_path = OUT / 'source-manifest-candidate.json'
    manifest_raw = manifest_path.read_bytes()
    manifest = json.loads(manifest_raw)
    result = {'mode': 'offline-inherited-source-review', 'liveQueriesThisRun': 0,
              'sourceManifestSha256': hashlib.sha256(manifest_raw).hexdigest(),
              'inheritedObservationAtUTC': manifest['atUTC'], 'workers': {},
              'deploymentReady': False, 'runtimeModified': False}
    for role, relative in ENTRYPOINTS.items():
        service = manifest['services'][role]
        expected = service['files'][relative]
        candidates = [OUT / 'source-blobs' / (expected + '.txt'),
                      ROOT / 'kinu-server-portability/server/source-blobs' / (expected + '.txt'),
                      ROOT / 'kinu-tabi-backend' / relative]
        matched = next((p for p in candidates if p.is_file() and
                        hashlib.sha256(p.read_bytes()).hexdigest() == expected), None)
        need(matched is not None, '缺少符合已發布指紋的來源，不可拿開發副本代替')
        tree = ast.parse(matched.read_bytes())
        main_function = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'main')
        calls = sorted({ast.unparse(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)})
        signal_calls = [name for name in calls if name in ('signal.signal', 'signal.sigwait', 'loop.add_signal_handler')]
        loops = [n for n in ast.walk(main_function) if isinstance(n, ast.While) and
                 isinstance(n.test, ast.Constant) and n.test.value is True]
        result['workers'][role] = {
            'entrypoint': relative, 'sha256': expected, 'imageId': service['imageId'],
            'localSource': str(matched.relative_to(ROOT)), 'sourceHashVerified': True,
            'unconditionalLoopCountInMain': len(loops), 'explicitSignalCallsInEntrypoint': signal_calls,
            'drainProtocolVerified': False,
            'requiredBeforeReplacement': ['trusted producer/claim fence kept until acceptance',
                                          'current active/uncertain work observation',
                                          'bound image/service/ticket and fresh timestamps',
                                          'approved maintenance window and post-update resume evidence'],
            'limitation': 'Static entrypoint review only; does not prove dependency behavior or live queue state.'}
    target = OUT / 'worker-drain-source-review.json'
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'workersHashVerified': len(result['workers']), 'deploymentReady': False,
                      'liveQueriesThisRun': 0, 'report': str(target)}))


if __name__ == '__main__':
    main()
