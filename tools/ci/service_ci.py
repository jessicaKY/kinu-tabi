"""Service CD tool checks and explicit reuse of verified, unchanged product CI.

Candidate only. Uses the existing six-job CI contract and never deploys.
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools/github-cd'))
from core import need
from adapters import request
from store import Store
import github_ci

REVIEWED_CONTROL_FILES={'.github/workflows/frontend-auto-prepare.yml',
    'tools/github-cd/github_ci.py','tools/github-cd/test_github_ci.py',
    'tools/github-cd/auto_prepare.py','tools/github-cd/test_auto_prepare.py','.github/workflows/ci.yml','.github/workflows/services-cd.yml',
    '.github/workflows/aws-services-cd.yml','tools/ci/service_ci.py','tools/ci/tests/test_service_ci.py',
    'tools/github-cd/ci-policy.json','tools/github-cd/adapters.py','tools/github-cd/cloud.py',
    'tools/github-cd/test_cloud.py','tools/github-cd/test_acceptance.py','tools/github-cd/README.md'}

def eligible(paths):
    return bool(paths) and all(p.startswith('tools/github-services/') or p in REVIEWED_CONTROL_FILES for p in paths)

def git(*args):return subprocess.check_output(['git',*args],cwd=ROOT).decode().strip()

def published_baseline(state):
    need(state.get('authority')=='github' and state.get('enabled') is True
         and state.get('macPublisherEnabled') is False,'發布權威不符')
    pub=state.get('published',{});ci=pub.get('ciEvidence',{})
    need(not pub.get('recoveryRequired') and github_ci.sha(pub.get('sourceCommit'))
         and ci.get('sourceCommit')==pub['sourceCommit']
         and github_ci.positive(ci.get('runId')) and github_ci.positive(ci.get('attempt')),
         '已發布基準或CI證據不符')
    return pub['sourceCommit']

def baseline_policy(baseline):
    # The baseline comes from the sole published-state authority. A replacement
    # candidate policy must never be used to verify the old published CI run.
    need(github_ci.sha(baseline),'已發布基準SHA不符')
    def unique(items):
        result={}
        for key,value in items:
            need(key not in result,'基準政策含重複欄位')
            result[key]=value
        return result
    policy=json.loads(git('show',baseline+':tools/github-cd/ci-policy.json'),object_pairs_hook=unique)
    github_ci.validate_policy(policy)
    return policy

def api(path):
    prefix='repos/jessicaKY/kinu-tabi/'
    suffix=path[len(prefix):] if path.startswith(prefix) else ''
    need(any(re.fullmatch(pattern,suffix) for pattern in (
        r'actions/runs/[1-9][0-9]{0,19}',
        r'actions/runs/[1-9][0-9]{0,19}/attempts/[1-9][0-9]{0,9}/jobs\?per_page=100',
        r'git/commits/[0-9a-f]{40}',r'git/trees/[0-9a-f]{40}\?recursive=1')),
        '端點不在唯讀CI證據範圍')
    return json.loads(request('https://api.github.com/'+path,{
        'Authorization':'Bearer '+os.environ['GH_TOKEN'],'Accept':'application/vnd.github+json',
        'User-Agent':'kinu-service-ci'},limit=4000000))

def reuse_receipt(state, head, paths, verify):
    old=published_baseline(state);ci=state['published']['ciEvidence']
    need(github_ci.sha(head) and old!=head and eligible(paths),'不是可沿用的純CD工具差異')
    proof=verify(old,ci['runId'],ci['attempt'])
    need(proof['passed'] is True and proof['sourceCommit']==old,'前版CI證據不符')
    return {'baseline':old,'candidate':head,'reusedProductEvidence':True,
            'baselineCiRun':ci['runId'],'paths':sorted(paths),
            'productTestsRerun':False,'deployment':False}

def product_unchanged(service, baseline, head, diff):
    need(service in ('frontend','backend','mcp') and github_ci.sha(baseline) and github_ci.sha(head),'來源或服務不符')
    paths=diff(baseline,head)
    need(eligible(paths),'存在產品或未知差異，不可沿用')
    return {'service':service,'baseline':baseline,'candidate':head,'result':'inherited-CI-evidence',
            'productTestsRerun':False}

def tool_tests():
    groups=['tools/github-cd','tools/github-services','tools/github-services/offline-release',
            'tools/github-services/aws-preparation','tools/github-services/aws-identity-review']
    env={k:os.environ[k] for k in ('PATH','HOME','LANG') if k in os.environ}
    env['PYTHONPATH']=str(ROOT/'tools/github-cd')
    # No runner tokens or cloud credentials are inherited by tests. Socket access
    # is disabled inside each test process; all provider operations use fakes.
    runner="""import socket,sys,unittest
def blocked(*a,**k):raise RuntimeError('Network forbidden in CD tests')
socket.socket.connect=blocked;socket.socket.connect_ex=blocked
suite=unittest.defaultTestLoader.discover(sys.argv[1],pattern='test_*.py')
result=unittest.TextTestRunner(verbosity=2).run(suite)
sys.exit(not result.wasSuccessful())
"""
    for folder in groups:
        subprocess.run([sys.executable,'-B','-c',runner,folder],cwd=ROOT,env=env,check=True,timeout=90)

def main():
    p=argparse.ArgumentParser();p.add_argument('--product',choices=['frontend','backend','mcp']);p.add_argument('--baseline')
    args=p.parse_args();head=git('rev-parse','HEAD')
    diff=lambda old,new:git('diff','--no-renames','--name-only',old,new,'--').splitlines()
    if args.product:
        print(json.dumps(product_unchanged(args.product,args.baseline,head,diff)));return
    tool_tests()
    receipt=None
    # PR/fork checks never obtain the shared-state token or reuse an unknown base.
    if os.environ.get('GITHUB_EVENT_NAME')=='push' and os.environ.get('GITHUB_REF')=='refs/heads/'+github_ci.BRANCH:
        state,_=Store(os.environ['GH_TOKEN']).read();base=published_baseline(state)
        paths=diff(base,head)
        if eligible(paths):
            policy=baseline_policy(base)
            receipt=reuse_receipt(state,head,paths,lambda sha,run,attempt:github_ci.collect(policy,sha,run,attempt,api=api))
    with open(os.environ['GITHUB_OUTPUT'],'a') as f:
        f.write('reuse_product='+str(receipt is not None).lower()+'\n')
        f.write('reuse_base='+(receipt['baseline'] if receipt else '')+'\n')
    print(json.dumps(receipt or {'reusedProductEvidence':False,'productChecks':'existing-selection'}))

if __name__=='__main__':main()
