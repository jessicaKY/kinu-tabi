"""Register one local member MCP connection; preserve existing tokens and settings."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shlex
import sys
import tempfile
import tomllib
from member_headers import authorization, ENDPOINT, ROOT

def set_values(text, section, values):
    """Change only named scalar keys in the exact TOML table."""
    headers = list(re.finditer(r'^[ \t]*\[([^\n\[\]]+)\][ \t]*(?:#.*)?$', text, re.M))
    normalize = lambda name: re.sub(r'[\s\"]', '', name)
    found = [i for i, match in enumerate(headers) if normalize(match[1]) == normalize(section)]
    if len(found) > 1:
        raise ValueError('重複的連線設定，請先檢查，未寫入。')
    if not found:
        return text.rstrip() + '\n\n[' + section + ']\n' + ''.join(k+' = '+v+'\n' for k,v in values.items())
    i=found[0]; start=headers[i].end(); end=headers[i+1].start() if i+1<len(headers) else len(text)
    body=text[start:end]
    for key,value in values.items():
        pattern=r'^[ \t]*'+re.escape(key)+r'[ \t]*=.*$'
        if re.search(pattern, body, re.M):
            body=re.sub(pattern,lambda _:key+' = '+value,body,flags=re.M)
        else:
            body=body.rstrip()+'\n'+key+' = '+value+'\n'
    separator='\n' if end==len(text) else '\n\n'
    return text[:start]+body.rstrip('\n')+separator+text[end:]

def configured_text(before, root=ROOT, executable=sys.executable):
    authorization(root)
    parsed=tomllib.loads(before)
    helper=shlex.join([executable,str(root/'scripts/member_headers.py')])
    after=set_values(before,'mcp_servers.kinu-tabi-member',{
        'url':json.dumps(ENDPOINT),'http_headers_helper':json.dumps(helper,ensure_ascii=False),
        'startup_timeout_sec':'25','tool_timeout_sec':'70','enabled':'true'})
    if 'kinu-tabi-cloud' in parsed.get('mcp_servers',{}):
        after=set_values(after,'mcp_servers.kinu-tabi-cloud',{'enabled':'false'})
    after=set_values(after,'plugins."kinu-tabi@kinu-tabi-local".mcp_servers.kinu-tabi',{'enabled':'false'})
    result=tomllib.loads(after)
    original={k:v for k,v in parsed.get('mcp_servers',{}).items()if k not in ('kinu-tabi-member','kinu-tabi-cloud')}
    assert all(result['mcp_servers'][k]==v for k,v in original.items())
    return after

def configure(config, root=ROOT):
    before=config.read_text() if config.exists() else ''
    after=configured_text(before,root)
    if after==before:return False
    config.parent.mkdir(parents=True,exist_ok=True)
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    if config.exists():
        backup=config.with_name(config.name+'.kinu-before-'+stamp)
        fd=os.open(backup,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w')as stream:stream.write(before)
    fd,path=tempfile.mkstemp(prefix='.kinu-member-',dir=config.parent)
    try:
        with os.fdopen(fd,'w')as stream:stream.write(after)
        os.chmod(path,0o600);os.replace(path,config)
    finally:
        Path(path).unlink(missing_ok=True)
    return True

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check',action='store_true',help='Validate token format only; no settings write or server call')
    args=parser.parse_args()
    try:
        if args.check:
            authorization();print('本人 token 格式與會員端點符合；尚未驗證遠端連線。')
        else:
            changed=configure(Path(os.environ.get('CODEX_HOME',Path.home()/'.codex'))/'config.toml')
            print('會員連線設定已更新。' if changed else '會員連線設定已符合。')
            print('原 token 未修改。重開 Codex 並建立新對話，先只檢查 connection_status 與試穿工具，不生圖。')
    except (ValueError,KeyError,OSError)as error:
        raise SystemExit(str(error))from None
