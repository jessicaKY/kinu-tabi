"""Read-only host audit for the fixed already-completed admin worker transaction.

Executed once through CloudShell's existing authorized read-only SSM diagnostic;
never installed as a deployment endpoint. No container/fence/database mutations.
"""
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path('/opt/kinu/cd')
TICKET = 'cde159b4c7ac1d986650315f997d630387b56604999c1d40442467ad3791cba8'
HOST_TICKET = '80dfa4b1cb7d905b022ce794b65b12311d9c725c0718bc1c8845e987e82b4332'


def main(program_sha):
    activation = json.loads((ROOT / 'executor-activation.json').read_text())
    assert activation['bundleSha256'] == 'ca74bcaf74c2cd8d07fee90ee6da928ea0fd5f4da22a0417f45f9c45047fb082'
    sys.path.insert(0, str(ROOT / 'executors' / activation['bundleSha256']))
    from common import digest
    from bootstrap_host import normalized_configuration, protected_file
    from worker_fence import FileFence
    from legacy_idle import ROLES
    import update_plan
    directory = ROOT / 'transactions' / HOST_TICKET
    context = json.loads(protected_file(directory / 'request.json'))
    assert digest(context) == HOST_TICKET and context['batchTicket'] == TICKET
    p = context['updatePlan']; result = json.loads(protected_file(directory / 'result.json'))
    expected = dict(update_plan.expected(p), requestTicket=HOST_TICKET, batchTicket=TICKET)
    assert set(result) == set(expected) | {'checkedAt'} and all(result[k] == v for k, v in expected.items())
    journal_raw = protected_file(directory / 'journal.jsonl')
    journal = [json.loads(line) for line in journal_raw.splitlines()]
    assert journal[-1]['phase'] == 'workers-update-complete' and journal[-1]['data'] == update_plan.expected(p)
    for role, b in p['baseline'].items():
        v = json.loads(subprocess.check_output(['docker', 'inspect', 'kinu-tabi-test-' + role + '-1']))[0]
        assert v['State']['Running'] and not v['State']['Paused']
        assert digest(normalized_configuration(v, role)) == b['configurationSha256']
        for path, h in b['composeFiles'].items():
            assert hashlib.sha256(protected_file(path)).hexdigest() == h
        order = v['Config']['Labels']['com.docker.compose.project.config_files'].split(',')
        if role in p['candidates']:
            c = p['candidates'][role]
            assert v['Id'] != b['containerId'] and v['Image'] == c['imageId'] and v['RestartCount'] == 0
            assert order == b['composeOrder'] + [str(directory / (role + '.yaml'))]
            proc = Path('/proc') / str(v['State']['Pid']) / 'root'
            for path, h in [('app/' + ROLES[role], c['sourceSha256']),
                            ('app/app/cd_worker_fence.py', c['fenceSha256']),
                            ('usr/local/share/kinu/worker-release.json', c['markerSha256'])]:
                assert hashlib.sha256((proc / path).read_bytes()).hexdigest() == h
            marker = json.loads((proc / 'usr/local/share/kinu/worker-release.json').read_text())
            assert marker['sourceMapSha256'] == c['sourceMapSha256'] and marker['service'] == role
            fence = FileFence(ROOT / 'worker-fences' / role, role, c['imageId'])
            with fence.locked():
                f = fence.read()
            assert f['ticket'] == HOST_TICKET and not f['paused'] and not f['uncertain']
        else:
            assert v['Id'] == b['containerId'] and v['Image'] == b['imageId'] and order == b['composeOrder']
            assert v['State']['StartedAt'] == b['startedAt'] and v['RestartCount'] == b['restarts']
        if role == 'api':
            assert v['State']['Health']['Status'] == 'healthy'
    health = json.loads(subprocess.check_output(['docker', 'exec', 'kinu-tabi-test-api-1', 'python', '-c',
        'import urllib.request;print(urllib.request.urlopen("http://127.0.0.1:8000/api/health",timeout=10).read().decode())']))
    data = health.get('data', health)
    assert data['status'] == 'ok' and data['database'] == 'connected' and data['schemaVersion'] == '0019_image_edits'
    print(json.dumps({'ticket': TICKET, 'requestTicket': HOST_TICKET, 'checkedAt': int(time.time()),
                      'originalResultSha256': digest(result), 'auditProgramSha256': program_sha,
                      'journalSha256': hashlib.sha256(journal_raw).hexdigest(),
                      'images': expected['images'], 'configurationSha256': expected['configurationSha256'],
                      'apiHealthy': True, 'otherServicesUnchanged': True, 'resumeVerified': True,
                      'sourcesVerified': True, 'configurationVerified': True, 'journalVerified': True}, sort_keys=True))
