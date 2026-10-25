"""Temporary loopback MCP Apps test host. Does not impersonate a ChatGPT host."""
import json
import os
from pathlib import Path
import socket
import httpx
import uvicorn
from starlette.applications import Starlette
from starlette.responses import HTMLResponse, JSONResponse
from starlette.routing import Route, Mount
from contextlib import asynccontextmanager
from selection_bridge import catalog_app, native_catalog_app, get_session, sessions, accept_selection, LOCAL, VERSION
from mcp.server.mcpserver.exceptions import ToolError
@asynccontextmanager
async def lifespan(app):
    async with catalog_app.router.lifespan_context(catalog_app):
        async with native_catalog_app.router.lifespan_context(native_catalog_app):
            yield

async def rpc(request):
    msg = await request.json()
    if msg.get('method') != 'tools/call' or msg.get('params', {}).get('name') not in ('open_outfit_picker', 'read_picker_options'):
        return JSONResponse({'error': {'code': -32601, 'message': 'Read-only picker tools only'}}, status_code=400)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=catalog_app), base_url='http://localhost:8000') as client:
            response = await client.post('/mcp', headers={'Accept': 'application/json, text/event-stream'}, json=msg)
        body = response.json()
        if body.get('result', {}).get('isError'):
            message = next((x.get('text') for x in body['result'].get('content', []) if x.get('type') == 'text'), '資料尚無法確認。')
            return JSONResponse({'jsonrpc': '2.0', 'id': msg.get('id'), 'error': {'code': -32000, 'message': message}})
        return JSONResponse(body)
    except (httpx.HTTPError, ValueError):
        return JSONResponse({'jsonrpc': '2.0', 'id': msg.get('id'), 'error': {'code': -32000, 'message': '本機MCP查詢暫時無法完成，偏好已保留。'}})

async def selection_status(request):
    try:
        session = get_session(request.path_params['sid'])
        return JSONResponse({'status': 'completed' if session['result'] else 'waiting', 'aiWaiting': session['waiting']}, headers={'Cache-Control': 'no-store'})
    except ToolError as exc:
        return JSONResponse({'error': str(exc)}, status_code=410)

async def selection_submit(request):
    if request.headers.get('origin') not in (None, 'http://127.0.0.1:58736', 'http://localhost:58736', LOCAL):
        return JSONResponse({'error': '跨來源送出不允許。'}, status_code=403)
    raw = await request.body()
    if len(raw) > 16384:
        return JSONResponse({'error': '選款資料過大。'}, status_code=413)
    try:
        data = await accept_selection(request.path_params['sid'], json.loads(raw))
        return JSONResponse({'status': 'completed', 'selection': data})
    except (ToolError, ValueError) as exc:
        return JSONResponse({'error': str(exc)}, status_code=400)

async def health(request):
    return JSONResponse({'status': 'ok', 'version': VERSION, 'productionVersion': '1.3.5', 'deploymentScope': 'isolated-preview', 'mcpEndpoint': '/mcp', 'productionPlugin': '1.3.5 unchanged'})

async def ui(request):
    return HTMLResponse(Path(__file__).with_name('local_picker.html').read_text(), headers={'Cache-Control': 'no-store'})

async def host(request):
    sid = request.query_params.get('selection')
    session_data = None
    if sid:
        try:
            entry = get_session(sid)
            session_data = {'selectionId': sid, 'label': entry['label'], 'draft': entry['result'] or entry['draft'], 'completed': entry['result'] is not None}
        except ToolError:
            pass
    page = '''<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>KINU TABI 互動選款體驗</title>
<style>body{margin:0;background:#f1f0e9;font-family:system-ui;color:#30392d}header,aside{max-width:1080px;margin:20px auto;padding:0 20px}header p{font-size:14px;line-height:1.7;color:#69735f}iframe{width:100%;height:1100px;border:0;background:#faf9f5}aside{background:#fff;border-radius:12px;padding:18px;overflow-wrap:anywhere}pre{white-space:pre-wrap;font-size:13px;line-height:1.6}h2{font-size:16px}button{padding:9px 14px;border:1px solid #b2bba4;background:#fff;border-radius:7px;cursor:pointer}</style>
<header><h2>KINU TABI・2.0.0-rc.1 測試版（正式版 1.3.5）</h2><p>這是獨立測試容器，使用真正的 MCP 工具查詢公開資料。先體驗圖片、腰帶切換與多人選款；下方顯示交給 AI 的資料。在 AI 對話透過體驗 MCP 開啟選款後，按確認就會把結果直接送回正在等待的原對話，不必複製貼上、不經輸入框。未連接對話時僅供預覽，不建立預約、不保留名額。</p><button id="reset">重新體驗</button></header>
<iframe id="picker" title="互動和服選款" src="/ui" sandbox="allow-scripts allow-same-origin"></iframe>
<aside><h2>選擇同步紀錄・測試容器</h2><pre id="context">選款後會顯示本次偏好。</pre><h2>交回對話・測試紀錄</h2><pre id="message">尚未送出。</pre></aside>
<script>
const selectionSession=__SELECTION_SESSION__;const frame=document.getElementById('picker');const draftKey='kinu-local-picker-draft-v1'+(selectionSession?':'+selectionSession.selectionId:'');let savedDraft=selectionSession?.draft||null;try{savedDraft=JSON.parse(localStorage.getItem(draftKey)||'null')||savedDraft;}catch(e){}if(savedDraft?.date&&savedDraft.date<new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Tokyo'}).format(new Date())){savedDraft.date=null;savedDraft.stockChecked=false;}let restorePending=!!savedDraft;document.getElementById('reset').onclick=()=>{localStorage.removeItem(draftKey);location.reload();};
document.getElementById('message').textContent=selectionSession?(selectionSession.completed?'這組搭配已送回「'+selectionSession.label+'」。修改時請在原對話重新開啟選款。':'已連接「'+selectionSession.label+'」；按確認後會直接送回這個對話。'):'尚未連接 AI 對話。請在新對話呼叫 kinu_tabi_preview 的 start_outfit_selection，開啟工具回傳的專用連結，AI 會透過 wait_for_outfit_selection 等待結果。';
if(selectionSession){setInterval(async()=>{try{const r=await fetch('/selection/'+encodeURIComponent(selectionSession.selectionId)+'/status');const st=await r.json();if(!r.ok){document.getElementById('message').textContent=st.error||'選款連線已到期，請回原對話重新開啟。';return;}if(st.status==='completed')return;if(st.aiWaiting)document.getElementById('message').textContent='原 AI 對話正在等待。選好後按確認，即會自動接續。';}catch(e){}},3000);}
window.addEventListener('message',async e=>{if(e.source!==frame.contentWindow)return;const m=e.data;if(!m||m.jsonrpc!=='2.0')return;
const reply=(result,error)=>frame.contentWindow.postMessage({jsonrpc:'2.0',id:m.id,...(error?{error}:{result})},location.origin);
try{if(m.method==='ui/initialize'){reply({protocolVersion:'2026-01-26',hostInfo:{name:'KINU TABI 測試容器',version:'2.0.0-rc.1'},hostCapabilities:{serverTools:{},updateModelContext:{},message:{}}});return;}
if(m.method==='ui/notifications/size-changed'){frame.style.height=Math.min(Math.max(m.params.height+20,600),2400)+'px';return;}
if(m.method==='tools/call'){const isInitial=m.params.name==='read_picker_options'&&!m.params.arguments?.store_id;if(isInitial&&restorePending&&savedDraft?.participants){m.params.arguments={party_size:savedDraft.participants.length,...(savedDraft.storeId&&savedDraft.date?{store_id:savedDraft.storeId,day:savedDraft.date}:{})};}const r=await fetch('/rpc',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({jsonrpc:'2.0',id:m.id,method:m.method,params:m.params})});const body=await r.json();reply(body.result,body.error);if(restorePending&&body.result?.structuredContent?.items){restorePending=false;setTimeout(()=>frame.contentWindow.postMessage({jsonrpc:'2.0',method:'ui/notifications/restore-draft',params:{...savedDraft,submitted:!!selectionSession?.completed}},location.origin),0);}return;}
if(m.method==='ui/update-model-context'){const text=m.params.content.map(x=>x.text||'').join('\\n');try{const d=JSON.parse(text.slice(text.indexOf('{')));localStorage.setItem(draftKey,JSON.stringify(d));savedDraft=d;document.getElementById('context').textContent=d.participants.map((p,i)=>'旅客 '+(i+1)+'：'+(p.kimonoName||'尚未選擇')+'＋'+(p.beltName||'尚未選擇')).join('\\n')+'\\n'+(d.stockChecked?'已重新查詢當日庫存與場次；尚未保留。':'庫存與場次尚未確認。');}catch(err){document.getElementById('context').textContent='偏好同步資料尚未完整，請重新查詢。';}reply({});return;}
if(m.method==='ui/message'){const text=m.params.content.map(x=>x.text||'').join('\\n');if(!selectionSession)throw Error('尚未連接AI對話；請從體驗MCP的start_outfit_selection開啟此頁。');const d=JSON.parse(text.slice(text.indexOf('{')));const response=await fetch('/selection/'+encodeURIComponent(selectionSession.selectionId)+'/submit',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(d)});const accepted=await response.json();if(!response.ok)throw Error(accepted.error||'尚未送回，請稍後重試。');document.getElementById('message').textContent='搭配已由MCP工具送回原對話，AI會自動接續。名額與和服尚未保留。';reply({});return;}
if(m.id!==undefined)reply(null,{code:-32601,message:'Unsupported method'});
}catch(err){reply(null,{code:-32000,message:err.message||'公開查詢暫時無法完成，請稍後再試。'});}});
</script></html>'''
    return HTMLResponse(page.replace('__SELECTION_SESSION__', json.dumps(session_data, ensure_ascii=False).replace('<', '\\u003c')), headers={'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer'})

app = Starlette(lifespan=lifespan, routes=[Route('/', host), Route('/ui', ui), Route('/rpc', rpc, methods=['POST']), Route('/health', health), Route('/selection/{sid}/status', selection_status), Route('/selection/{sid}/submit', selection_submit, methods=['POST']), Mount('/catalog', app=catalog_app), Mount('/', app=catalog_app)])
if __name__ == '__main__':
    sock = socket.socket()
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    remote = LOCAL.startswith('https://')
    sock.bind(('0.0.0.0' if remote else '127.0.0.1', int(os.environ.get('PORT', '8001')) if remote else 58736))
    port = sock.getsockname()[1]
    Path(__file__).with_name('preview-address.json').write_text(json.dumps({'url': f'http://127.0.0.1:{port}/', 'temporary': True, 'mcpEndpoint': f'http://127.0.0.1:{port}/mcp', 'nativeSelectionBridge': True}))
    print(f'PREVIEW http://127.0.0.1:{port}/', flush=True)
    uvicorn.Server(uvicorn.Config(app, log_level='warning')).run(sockets=[sock])
