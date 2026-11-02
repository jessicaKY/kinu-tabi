"""Run local Phase 2A contracts using cached images and an ephemeral Unix-socket DB."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import uuid

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PG = 'postgres:16-bookworm'
API = 'kinu-portable:25bd844c4a5915b4-api'
MCP = 'kinu-portable-mcp:b9a16757afdd4ec6'
CONTRACTS = ['booking-openapi.json', 'mcp-tools.json']


def run(args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--record', action='store_true', help='Replace reviewed snapshots; inspect the Git diff.')
    parser.add_argument('--context', default='colima')
    parser.add_argument('--node', default='node', help='Node 24 executable')
    opts = parser.parse_args()
    docker = ['docker', '--context', opts.context]
    endpoint = subprocess.check_output(['docker','context','inspect',opts.context,'--format','{{.Endpoints.docker.Host}}'], text=True).strip()
    if not endpoint.startswith('unix://'):
        raise RuntimeError('Local Docker socket required')
    major = subprocess.check_output([opts.node, '-p', 'process.versions.node.split(".")[0]'], text=True).strip()
    if major != '24':
        raise RuntimeError('Use --node with a Node 24 executable')
    images = {image:subprocess.check_output([*docker,'image','inspect',image,'--format','{{.Id}}'],text=True).strip()
              for image in (PG,API,MCP)}
    base = 'kinu-phase2a-' + uuid.uuid4().hex[:16]
    sock = base + '-socket'
    with tempfile.TemporaryDirectory(prefix='.phase2a-',dir=ROOT) as tmp, ExitStack() as cleanup:
        stage = Path(tmp)
        source = stage/'source'
        results = stage/'results'
        results.mkdir()
        # Only the versioned inputs are exposed to the app containers.
        files = subprocess.check_output(['git','ls-files','-z','--','backend/app','backend/data','backend/migrations',
                'backend/alembic.ini','backend/tests/verify_core_journey.py','backend/tests/verify_lifecycle.py',
                'mcp-preview'],cwd=ROOT).decode().split('\0')
        for name in filter(None,files):
            origin = ROOT/name
            if origin.is_symlink() or name.split('/')[-1].startswith('.env'):
                raise RuntimeError('Unexpected fixture input: ' + name)
            dst = source/name
            dst.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(origin,dst)
        (source/'backend/tests/__init__.py').touch()
        run([*docker,'volume','create',sock])
        cleanup.callback(run,[*docker,'volume','rm',sock])
        db='phase2a_core_journey_check'
        run([*docker,'run','--rm','--pull','never','--network','none','-d','--name',base,
             '--tmpfs','/var/lib/postgresql/data:rw,size=512m','-v',sock+':/var/run/postgresql',
             '-e','POSTGRES_HOST_AUTH_METHOD=trust','-e','POSTGRES_USER=fixture','-e','POSTGRES_DB='+db,
             images[PG],'-c','listen_addresses='])
        cleanup.callback(run,[*docker,'rm','-f',base])
        for _ in range(60):
            ready=subprocess.run([*docker,'exec',base,'sh','-ec',
                'test "$(cat /proc/1/comm)" = postgres && pg_isready -q -U fixture -d phase2a_core_journey_check'])
            if ready.returncode==0:
                break
            time.sleep(0.5)
        else:
            raise RuntimeError('Temporary PostgreSQL did not start')

        shared=[*docker,'run','--rm','--pull','never','--network','none','--read-only','--tmpfs','/tmp:rw',
                '-v',str(HERE)+':/contracts:ro','-v',str(results)+':/results:rw',
                '-v',str(source/'backend')+':/app:ro','-w','/app','--entrypoint','/usr/bin/env']
        env=['-i','PATH=/usr/local/bin:/usr/bin:/bin','HOME=/tmp','PYTHONDONTWRITEBYTECODE=1',
             'PYTHONUNBUFFERED=1','RETENTION_DIRECTORY=/tmp/retention','TRY_ON_DIRECTORY=/tmp/media']
        run([*shared,'-v',sock+':/sock:ro','-v',str(source/'backend/data/catalog')+':/catalog:ro',
             images[API],*env,'PYTHONPATH=/app','DATABASE_URL=postgresql+psycopg://fixture@/'+db+'?host=/sock',
             'python','/contracts/backend_contract.py'])
        # Run only the consumer module and its real TS dependency. The OS denies
        # sockets (including localhost); Node also limits file access to this fixture.
        for name in ('tools/contracts/react-consumer.mjs','react/src/lib/bookingQuote.ts','react/package.json'):
            dst = stage/name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT/name, dst)
        run(['/usr/bin/sandbox-exec','-p','(version 1)(allow default)(deny network*)',
             opts.node,'--permission','--allow-fs-read='+tmp,
             str(stage/'tools/contracts/react-consumer.mjs'),str(results/'quote.json')],
            cwd=stage, env={'HOME':tmp,'PATH':os.defpath})
        run([*shared,'-v',str(source/'mcp-preview')+':/preview:ro',images[MCP],*env,
             'PYTHONPATH=/app:/preview','MCP_ALLOWED_HOSTS=testserver,localhost',
             'MCP_API_BASE_URL=http://127.0.0.1:1','python','/contracts/mcp_contract.py'])
        for name in CONTRACTS:
            generated = (results/name).read_text()
            if opts.record:
                (HERE/name).write_text(generated)
            elif json.loads(generated) != json.loads((HERE/name).read_text()):
                raise RuntimeError('Contract changed: ' + name + '. Review before --record.')
        print('Contracts', 'recorded' if opts.record else 'matched', images)
    print('Removed disposable PostgreSQL container, PGDATA and socket volume.')


if __name__=='__main__':
    main()
