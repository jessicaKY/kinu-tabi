"""Fresh local databases; mounted current source, no production restart or Google."""
from datetime import datetime, timezone
import json
import os
import sys
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
stamp = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')
out = ROOT / 'docs' / ('selected-outfit-acceptance-' + stamp)
out.mkdir()
report = {'googleCalls': 0, 'productionModified': False, 'results': []}
for module, suffix in [('verify_selected_outfits', 'selected_outfit_check'),
                       ('verify_try_on', 'try_on_check'),
                       ('verify_mcp_try_on', 'mcp_try_on_check'),
                       ('verify_saved_looks', 'looks_check')]:
    if '--selected-only' in sys.argv and module != 'verify_selected_outfits':
        continue
    name = 'kinu_' + stamp + '_' + suffix
    subprocess.run(['docker','compose','exec','-T','db','sh','-c',
        'createdb -U "$POSTGRES_USER" "$1"','sh',name], cwd=ROOT, check=True, capture_output=True)
    env = {**os.environ, 'ACCEPTANCE_DATABASE': name}
    command = ['docker','compose','-f','compose.yaml','-f','compose.acceptance.yaml','run','--rm','--no-deps',
        '-v',str(ROOT/'app')+':/app/app:ro','-v',str(ROOT/'migrations')+':/app/migrations:ro','acceptance']
    log = out / (module + '.log')
    for args in ([('alembic','upgrade','head')] if module == 'verify_selected_outfits' else []) + [('python','-m','tests.'+module)]:
        result = subprocess.run(command+list(args), cwd=ROOT, env=env, capture_output=True, text=True)
        with log.open('a') as f:
            f.write(result.stdout + result.stderr)
        if result.returncode:
            break
    report['results'].append({'suite':module,'database':name,'passed':result.returncode==0,'log':str(log)})
    print(('PASS ' if result.returncode==0 else 'FAIL ')+module,flush=True)
    if result.returncode:
        print((result.stdout+result.stderr)[-2400:],flush=True)
    (out/'report.json').write_text(json.dumps(report,indent=2)+'\n')
report['passed'] = all(r['passed'] for r in report['results'])
(out/'report.json').write_text(json.dumps(report,indent=2)+'\n')
print('Report: '+str(out/'report.json'),flush=True)
raise SystemExit(0 if report['passed'] else 1)
