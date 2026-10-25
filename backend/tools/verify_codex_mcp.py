"""Ask the native Codex app server to discover KINU tools; never start a model turn."""
import json
from pathlib import Path
import select
import subprocess
import time

CLI='/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex'
p=subprocess.Popen([CLI,'app-server','--stdio'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,bufsize=1)
def request(identifier,method,params):
    p.stdin.write(json.dumps({'id':identifier,'method':method,'params':params})+'\n');p.stdin.flush()
    deadline=time.monotonic()+90
    while time.monotonic()<deadline:
        if select.select([p.stdout],[],[],1)[0]:
            line=p.stdout.readline()
            if not line: raise RuntimeError('Native Codex stopped')
            value=json.loads(line)
            if value.get('id')==identifier:
                if 'error' in value: raise RuntimeError('Native Codex request rejected: '+method)
                return value['result']
    raise RuntimeError('Native Codex discovery timed out')
try:
    request(1,'initialize',{'clientInfo':{'name':'kinu_readonly_acceptance','version':'1.0'},'capabilities':{'experimentalApi':True}})
    p.stdin.write(json.dumps({'method':'initialized'})+'\n');p.stdin.flush()
    result=request(2,'mcpServerStatus/list',{'serverName':'kinu-tabi-cloud','detail':'toolsAndAuthOnly'})
    # Server metadata and schemas contain no token. Only persist a compact safe proof.
    servers=result.get('data',[])
    target=next((s for s in servers if s.get('name')=='kinu-tabi-cloud'),None)
    if target is None: raise RuntimeError('KINU server missing from native discovery')
    tools=target.get('tools',{})
    names=sorted(tools if isinstance(tools,dict) else [t['name'] for t in tools])
    proof={'client':'Codex native app-server','server':target['name'],'toolCount':len(names),'tools':names,'modelTurnsStarted':0}
    assert len(names)==14, 'Native discovery did not return all 14 tools'
    path=Path(__file__).resolve().parents[1]/'docs/codex-mcp-discovery-2026-10-23.json'
    path.write_text(json.dumps(proof,indent=2)+'\n')
    print(json.dumps(proof))
finally:
    p.terminate()
    try:p.wait(timeout=5)
    except subprocess.TimeoutExpired:p.kill()
