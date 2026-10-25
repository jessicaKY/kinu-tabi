"""Local, ephemeral MCP selection sessions. No booking/member/payment writes."""
import asyncio
from collections import Counter
import json
import base64
import hashlib
import os
from pathlib import Path
from urllib.parse import urlsplit
import re
import secrets
import time
import httpx
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, TextContent, ImageContent, ToolAnnotations
from app.outfit_picker import register_picker, WORKFLOW, READ
from app.catalog_mcp import build_catalog_app

ORIGIN = 'https://www.jessicakylin.com'
VERSION = json.loads(Path(__file__).with_name('VERSION.json').read_text())['version']
LOCAL = os.environ.get('KINU_PICKER_PUBLIC_ORIGIN', 'http://127.0.0.1:58736').rstrip('/')
parsed_origin = urlsplit(LOCAL)
if parsed_origin.username or parsed_origin.password or parsed_origin.query or parsed_origin.fragment or parsed_origin.path or not (parsed_origin.scheme == 'https' or LOCAL in ('http://127.0.0.1:58736', 'http://localhost:58736')):
    raise RuntimeError('A canonical HTTPS origin or the existing loopback preview is required')
TTL = 30 * 60
sessions = {}

async def public_get(path, binary=False):
    try:
        async with httpx.AsyncClient(base_url=ORIGIN, timeout=20, follow_redirects=False, trust_env=False) as client:
            response = await client.get(path)
            if response.status_code != 200 or len(response.content) > 1024 * 1024:
                raise ToolError('公開資料暫時無法查詢；請保留偏好，稍後再試。')
            return response.content if binary else response.json()
    except (httpx.HTTPError, ValueError):
        raise ToolError('公開資料暫時無法查詢；請保留偏好，稍後再試。') from None

mcp = MCPServer('KINU TABI 2.0.0', version=VERSION, instructions=WORKFLOW + '''
This is the KINU TABI 2.0.0 public catalog and interactive picker. Public queries never reserve stock or create bookings.
At the beginning of EVERY new booking, including returning customers, first call list_stores and list_plans, introduce ALL active stores and plans with their actual differences, then ask city and party size. Do not proactively assume the previous itinerary. If a plan is still missing after selection, list the actual plan choices before asking; never make the customer remember the menu. All six steps remain unchanged. This public surface has no booking/payment write tools. At step 6 show the full summary and obtain explicit user confirmation. Use the existing authenticated member draft workflow only when configured, otherwise use the installed local booking_link.py handoff helper to return all six-step answers to the official website. Contact details belong only in the local handoff fragment or authenticated member flow, never public picker arguments. Website rechecks availability and inventory, quotes and takes payment; do not claim booking, holds or payment success.
For clients without inline MCP Apps UI: call start_outfit_selection (pass any explicitly chosen time in selected_time), show the returned page_url as a clickable link (open it in the in-app browser if supported), then call wait_for_outfit_selection with that selection_id. The user chooses images in the page. The tool returns those exact choices when the user confirms; continue this SAME conversation without asking the user to paste or send a new prompt. A pending response is NOT completion: wait again while the selection is active. No q= URL or clipboard handoff. Do not claim success before status=completed. A standalone page can only return to the conversation that owns its selection session.
''')
register_picker(mcp, public_get)
native_catalog_app = build_catalog_app()


async def scene_image(path):
    if not re.fullmatch(r'/api/try-on/edit-assets/[A-Za-z0-9_-]{1,128}', path):
        raise ToolError('Unexpected official scene path')
    async with httpx.AsyncClient(base_url=ORIGIN, timeout=25, follow_redirects=False, trust_env=False) as client:
        async with client.stream('GET', path) as response:
            if response.status_code != 200:
                raise ToolError('官網場景圖片暫時無法讀取，請保留選擇。')
            mime = response.headers.get('content-type', '').split(';')[0]
            if mime not in ('image/png', 'image/jpeg'):
                raise ToolError('官網場景圖片格式不符。')
            image = bytearray()
            async for chunk in response.aiter_bytes():
                image.extend(chunk)
                if len(image) > 7 * 1024 * 1024:
                    raise ToolError('官網場景圖片超過大小上限。')
    return bytes(image), mime


@mcp.tool(annotations=READ)
async def get_scene_options(scene_id: str | None = None) -> CallToolResult:
    """Show official KINU TABI AI background scene references and native images; no token or quota.
    Read these before external web searches when the customer asks about scenes. These are AI
    composition backgrounds, NOT guaranteed physical photo locations, routes or booking inclusions.
    No generation. For an owned MCP result, use member check_scene_readiness before separate approval.
    """
    data = (await public_get('/api/try-on/edit-options'))['data']
    scenes = [r for r in data['assets'] if r['kind'] == 'SCENE' and (scene_id is None or r['id'] == scene_id)]
    if not scenes or len(scenes) > 3:
        raise ToolError('查無可展示的官網場景，請保留偏好並查看官網 AI 試穿頁。')
    value = {'enabled': data['enabled'], 'scenes': scenes, 'kind': 'AI_BACKGROUND_REFERENCE',
             'customerPageUrl': ORIGIN + '/try-on', 'generationCreated': False, 'quotaCost': 0,
             'instruction': '依名稱展示實際場景圖片，說明這是AI合成背景，不是已安排的實際外拍地點。'}
    contents = [TextContent(type='text', text=json.dumps(value, ensure_ascii=False))]
    for row in scenes:
        image, mime = await scene_image(row['imageUrl'])
        if hashlib.sha256(image).hexdigest() != row['sha256']:
            raise ToolError('官網場景素材校驗失敗，不展示替代圖片。')
        contents.append(ImageContent(type='image', data=base64.b64encode(image).decode(), mimeType=mime))
    return CallToolResult(content=contents, structuredContent=value)


@mcp.tool(annotations=READ)
async def get_catalog_images(selections: list[dict]) -> CallToolResult:
    """Read 1–3 existing catalog previews as native images; no image generation or holds.
    Preserves the 1.3.5 read-only image contract. Prefer start/wait for interactive selection.
    """
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=native_catalog_app), base_url=LOCAL) as client:
        response = await client.post('/mcp', headers={'Accept': 'application/json, text/event-stream'},
            json={'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                  'params': {'name': 'get_catalog_images', 'arguments': {'selections': selections}}})
        response.raise_for_status()
        data = response.json()
        if 'error' in data:
            raise ToolError('公開圖片工具暫時無法查詢。')
        return CallToolResult.model_validate(data['result'])

async def options(store_id=None, day=None, party_size=2):
    result = await mcp.call_tool('read_picker_options', {'store_id': store_id, 'day': day, 'party_size': party_size})
    # SDK returns a validated CallToolResult for annotated native handlers.
    if not isinstance(result, CallToolResult):
        result = CallToolResult.model_validate(result)
    if result.is_error:
        raise ToolError(next((x.text for x in result.content if x.type == 'text'), '日期與庫存尚無法確認。'))
    return result.structured_content


def get_session(selection_id):
    session = sessions.get(selection_id)
    if session is None or time.monotonic() >= session['expires']:
        raise ToolError('選款連線已到期，請從原 AI 對話重新開啟；不會帶入舊日期。')
    return session


def result(data):
    return CallToolResult(content=[TextContent(type='text', text=json.dumps(data, ensure_ascii=False))], structuredContent=data)


@mcp.tool(annotations=READ)
async def list_stores() -> CallToolResult:
    """Read ALL currently active public stores for the six-step booking introduction.
    Show city and store names before asking which city. Never assume a returning customer's old store.
    """
    data = await public_get('/api/stores')
    return result(data)


@mcp.tool(annotations=READ)
async def list_plans() -> CallToolResult:
    """Read current public plans, party sizes and photography inclusions.
    Introduce every active option in consumer-friendly language before asking for a plan.
    Public prices are not a formal quote. No membership, holds or payment actions.
    """
    return result(await public_get('/api/plans'))


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=False, openWorldHint=False))
async def start_outfit_selection(store_id: str | None = None, day: str | None = None,
        party_size: int = 2, roles: list[str] | None = None, conversation_label: str = '本次選款',
        selected_time: str | None = None) -> CallToolResult:
    """Open a private image-selection session for THIS conversation, 1–3 guests.
    Show/open page_url, then immediately call wait_for_outfit_selection. The browser's confirmation
    returns actual selections through that waiting MCP tool; no copy/paste or composer prefill.
    Preserve existing six-step answers. store/day optional; dated checks require both.
    roles, if supplied, must contain FEMALE/MALE for every guest. No booking or hold is created.
    selected_time is an explicitly chosen HH:MM JST time, never a default; it is rechecked on submit.
    """
    data = await options(store_id, day, party_size)
    if roles is not None and (len(roles) != party_size or any(x not in ('FEMALE', 'MALE') for x in roles)):
        raise ToolError('每位角色請使用FEMALE或MALE，且人數須相符。')
    if selected_time is not None:
        if not re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]', selected_time) or not (store_id and day):
            raise ToolError('已選時段須為日本時間HH:MM，並同時提供門市與日期。')
        if selected_time not in data['availableTimes']:
            raise ToolError('原選時段已開始或無法接待全員，請重新選擇可用時段。')
    # Expired sessions are removed; live sessions are never evicted by another conversation.
    for key in list(sessions):
        if time.monotonic() >= sessions[key]['expires']:
            del sessions[key]
    if len(sessions) >= 32:
        raise ToolError('目前體驗連線較多，請稍後再開啟。')
    sid = secrets.token_urlsafe(24)
    draft = {'storeId': store_id, 'date': day, 'participants': [
        {'participantId': 'guest_' + str(i+1), 'role': (roles or ['FEMALE']*party_size)[i],
         'kimonoId': None, 'beltId': None} for i in range(party_size)]}
    sessions[sid] = {'expires': time.monotonic()+TTL, 'draft': draft, 'event': asyncio.Event(),
                     'result': None, 'label': conversation_label[:80], 'initial': data, 'waiting': False,
                     'selected_time': selected_time}
    return result({'status': 'waiting_for_selection', 'selection_id': sid,
        'page_url': LOCAL + '/?selection=' + sid, 'label': conversation_label[:80],
        'next_tool': 'wait_for_outfit_selection', 'expires_in_seconds': TTL,
        'stockChecked': data['stockChecked'], 'slotStatus': data['slotStatus'],
        'availableTimes': data['availableTimes'], 'selectedTime': selected_time,
        'checkedAt': data['checkedAt'],
        'instruction': '請開啟選款頁並在同一對話呼叫wait_for_outfit_selection等待。只有completed才表示收到；不讓使用者複製貼上或另發提示。',
        'workflow': WORKFLOW, 'holdsInventory': False, 'bookingConfirmed': False})


@mcp.tool(annotations=READ)
async def wait_for_outfit_selection(selection_id: str, timeout_seconds: int = 50) -> CallToolResult:
    """Wait for this conversation's user to confirm image choices in the browser.
    Returns completed with canonical names/IDs only after a fresh date/party/stock check.
    pending means keep waiting with this tool, not ask for another user message. No writes/holds.
    """
    if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 55:
        raise ToolError('等待秒數須介於1與55。')
    session = get_session(selection_id)
    session['waiting'] = True
    try:
        if session['result'] is None:
            try:
                await asyncio.wait_for(session['event'].wait(), timeout=timeout_seconds)
            except TimeoutError:
                return result({'status': 'pending', 'selection_id': selection_id,
                    'instruction': '尚未收到確認，請保持同串並再次呼叫wait_for_outfit_selection，不要要求使用者貼上或重新送提示。'})
        get_session(selection_id)
        return result({'status': 'completed', 'selection': session['result'], 'workflow': WORKFLOW,
            'instruction': '實際選款已由MCP工具收到。以名稱確認各位選擇，保留先前已給資料，只補原六步尚缺項；方案未選時先用list_plans展示實際選項，不讓客人自己回想。itineraryChanged為true時原時段只視為偏好，須重新確認，不能把null還原成舊的有效時段。已選的同日時段仍須確認尚未開始且在availableTimes中；不可憑有其他時段就認定原時段可預約。不展示內部ID，不再搜尋外店圖片。'})
    finally:
        session['waiting'] = False


async def accept_selection(selection_id, incoming):
    session = get_session(selection_id)
    if session['result'] is not None:
        raise ToolError('這個選款連線已送出，請在原對話開啟新連線再修改。')
    if not isinstance(incoming, dict):
        raise ToolError('選款資料格式不正確。')
    people = incoming.get('participants')
    if not isinstance(people, list) or not 1 <= len(people) <= 3:
        raise ToolError('請替1至3位旅客各選一套。')
    store, day = incoming.get('storeId'), incoming.get('date')
    # Handoff of dated bookings requires both fields; no preview is relabelled as verified.
    if not store or not day:
        raise ToolError('送回對話前請選擇門市與日期，確認當日庫存及場次。')
    fresh = await options(store, day, len(people))
    if not fresh['stockChecked'] or fresh['slotStatus'] != 'AVAILABLE':
        raise ToolError('當日沒有已確認可接待全員的場次；偏好保留，請重新選擇日期。')
    selected_time = (session['selected_time'] if store == session['draft']['storeId']
                     and day == session['draft']['date'] else None)
    if selected_time and selected_time not in fresh['availableTimes']:
        raise ToolError('原選時段已開始或名額不足；請回原對話改選可用時段，其他搭配偏好仍保留。')
    canonical, need = [], Counter()
    for i, person in enumerate(people):
        if not isinstance(person, dict):
            raise ToolError('請逐位選擇搭配。')
        item = next((x for x in fresh['items'] if x['id'] == person.get('kimonoId')), None)
        if item is None or item['gender'] != person.get('role'):
            raise ToolError('所選和服與穿搭角色不符，請重新選擇。')
        belt = person.get('beltId')
        variant = next((x for x in item['variants'] if x['beltId'] == belt), None)
        if variant is None or (item['gender'] == 'MALE' and belt is not None):
            raise ToolError('所選腰帶不適用；男生沒有可選配件。')
        need[item['id']] += 1
        if belt:
            need[belt] += 1
        canonical.append({'participantId': 'guest_'+str(i+1), 'role': item['gender'],
            'kimonoId': item['id'], 'kimonoName': item['name'], 'beltId': belt, 'beltName': variant['name']})
    quantities = {}
    for item in fresh['items']:
        quantities[item['id']] = (item['name'], item['remainingQuantity'])
        for v in item['variants']:
            if v['beltId']:
                quantities[v['beltId']] = (v['name'], v['remainingQuantity'])
    for key, qty in need.items():
        name, remaining = quantities.get(key, ('所選搭配', None))
        if not isinstance(remaining, int) or remaining < qty:
            raise ToolError(name+'當日庫存不足，請替其中一位選擇畫面中有庫存的其他搭配。')
    # Confirming twice concurrently must not overwrite the first accepted choice.
    get_session(selection_id)
    if session['result'] is not None:
        raise ToolError('這組偏好已送出，請回原對話接續。')
    session['result'] = {'step': 3, 'storeId': store, 'date': day, 'participants': canonical,
        'itineraryChanged': store != session['draft']['storeId'] or day != session['draft']['date'],
        'stockChecked': True, 'slotStatus': fresh['slotStatus'], 'availableTimes': fresh['availableTimes'],
        'checkedAt': fresh['checkedAt'], 'selectedTime': selected_time, 'selectedPlan': None,
        'photography': None, 'holdsInventory': False, 'bookingConfirmed': False}
    session['event'].set()
    return session['result']

catalog_app = mcp.streamable_http_app(json_response=True, stateless_http=True,
    max_request_body_size=32768, transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True, allowed_hosts=['127.0.0.1:*', 'localhost:*', 'testserver', parsed_origin.netloc],
        allowed_origins=['http://127.0.0.1:*', 'http://localhost:*', LOCAL]))
