"""Read-only MCP Apps outfit-picker prototype; business writes stay on the website."""
import asyncio
import hashlib
from datetime import date, datetime
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo

from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, TextContent, ToolAnnotations

HTML = Path(__file__).with_name('outfit_picker.html').read_text()
URI = 'ui://kinu-tabi/outfit-picker-' + hashlib.sha256(HTML.encode()).hexdigest()[:12] + '.html'
WORKFLOW = ('原六步固定為：1 門市與人數（含方案、每位角色）；2 日期時段（日本時間）；'
    '3 逐人搭配；4 攝影加值；5 聯絡資料（姓名、Email、含國碼電話）；6 摘要確認。'
    '卡片只取得第3步與畫面中明確提供的門市、日期、人數，不代表已選方案、時段或攝影。'
    '收到卡片偏好後，簡短確認兩位各自選擇，保留對話已明確提供的資料，只問尚缺的原步驟資料；'
    '不得重編六步或替客人預選時段、方案、攝影。圖片只使用卡片內官網實際搭配，不搜尋或展示其他商店示意圖，'
    '不得生成替代圖片。保留日本時間日期/同日時段、12個曆月窗口、全員名額和逐人合計庫存檢查。'
    '查詢不是保留名額或建立預約。')
READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)


def register_picker(mcp, get):
    @mcp.resource(URI, name='kinu-outfit-picker', title='KINU TABI 互動選款',
        mime_type='text/html;profile=mcp-app',
        meta={'openai/widgetDescription': 'KINU TABI 第3步逐人搭配。官網實際穿搭圖已在卡片中展示，勿搜尋其他店家圖片。' + WORKFLOW, 'openai/ui': {'availableDisplayModes': ['inline']}, 'ui': {'prefersBorder': True, 'csp': {
            'connectDomains': [], 'resourceDomains': ['https://www.jessicakylin.com']}}})
    def picker_resource() -> str:
        return HTML

    mcp.resource('ui://kinu-tabi/outfit-picker-v1.html', name='kinu-outfit-picker-v1-compat',
        mime_type='text/html;profile=mcp-app')(picker_resource)

    mcp.resource('ui://kinu-tabi/outfit-picker-v2.html', name='kinu-outfit-picker-v2-compat',
        mime_type='text/html;profile=mcp-app')(picker_resource)

    async def options(store_id=None, day=None, party_size=2):
        if type(party_size) is not int or not 1 <= party_size <= 3:
            raise ToolError('請選1至3位。')
        if (store_id is None) != (day is None):
            raise ToolError('查庫存需要同時指定門市與完整日期。')
        if day is not None:
            try:
                chosen = date.fromisoformat(day)
            except (ValueError, TypeError):
                raise ToolError('請使用YYYY-MM-DD日期。') from None
            if chosen < datetime.now(ZoneInfo('Asia/Tokyo')).date():
                raise ToolError('日本時間已過的日期不能預約。')
        catalog, manifest, stores = await asyncio.gather(get('/api/kimonos'),
            get('/assets/chat-previews-v1/manifest.json'), get('/api/stores'))
        active_stores = [{'id': x['id'], 'name': x['name']} for x in stores['data'] if x.get('isActive', True)]
        quantities = None
        availability = None
        slot_status = 'UNKNOWN'
        available_times = []
        if store_id is not None:
            if store_id not in {x['id'] for x in active_stores}:
                raise ToolError('此門市未啟用。')
            window = await get('/api/booking-window')
            window = window.get('data', window)
            end = window.get('through') or window.get('to') or window.get('toDate') or window.get('maxDate')
            if end and day > end:
                raise ToolError('此日期尚未開放預約。')
            inventory, availability = await asyncio.gather(
                get('/api/stores/' + store_id + '/inventory?date=' + day),
                get('/api/stores/' + store_id + '/availability?from=' + day + '&to=' + day + '&partySize=' + str(party_size)))
            slots = availability.get('data', [])
            now = datetime.now(ZoneInfo('Asia/Tokyo'))
            for slot in slots if isinstance(slots, list) else []:
                starts = slot.get('startTime', '')
                try:
                    instant = datetime.fromisoformat(day + 'T' + starts).replace(tzinfo=ZoneInfo('Asia/Tokyo'))
                except (TypeError, ValueError):
                    continue
                if (slot.get('capacitySufficient') is True and slot.get('bookingEnabled') is True
                        and type(slot.get('remainingCapacity')) is int and slot['remainingCapacity'] >= party_size and instant > now):
                    available_times.append(starts)
            if available_times:
                slot_status = 'AVAILABLE'
            else:
                days = availability.get('meta', {}).get('days', [])
                reported = next((x.get('status') for x in days if x.get('date', day) == day), 'UNKNOWN')
                slot_status = reported if reported in {'FULL', 'CLOSED', 'NOT_OPEN', 'NOT_SCHEDULED', 'ENDED', 'PAST'} else 'UNKNOWN'
            rows = inventory.get('data', inventory)
            if isinstance(rows, dict):
                rows = rows.get('items')
            if not isinstance(rows, list):
                raise ToolError('當日庫存尚無法確認。')
            quantities = {}
            for row in rows:
                key = row.get('resourceId', row.get('resource_id'))
                value = row.get('remainingQuantity', row.get('remaining_quantity'))
                if key and type(value) is int:
                    quantities[key] = value
        previews = {x['sourcePath']: x['thumbnailPath'] for x in manifest['images']}
        garments = []
        for row in catalog['data']:
            if not row.get('isActive', True):
                continue
            variants = []
            raw = row.get('outfitPreviews') or [{'beltId': None, 'imageUrl': row.get('outfitPreviewUrl') or row.get('imageUrl')}]
            for preview in raw:
                belt = preview.get('beltId')
                if row['gender'] == 'MALE' and belt is not None:
                    continue
                source = preview.get('imageUrl', '')
                if source.startswith('https://www.jessicakylin.com'):
                    source = source.removeprefix('https://www.jessicakylin.com')
                thumbnail = previews.get(source)
                if not thumbnail or not re.fullmatch(r'/assets/chat-previews-v1/[A-Za-z0-9_-]+\.jpg', thumbnail):
                    continue
                variants.append({'beltId': belt, 'name': preview.get('beltName') or ('基本搭配' if row['gender'] == 'MALE' else '基本腰帶'),
                    'imageUrl': 'https://www.jessicakylin.com' + thumbnail,
                    'remainingQuantity': None if quantities is None or belt is None else quantities.get(belt, 0)})
            if variants:
                garments.append({'id': row['id'], 'name': row['name'], 'gender': row['gender'],
                    'remainingQuantity': None if quantities is None else quantities.get(row['id'], 0), 'variants': variants})
        return {'pickerVersion': '2.0.0-rc.1', 'items': garments, 'stores': active_stores,
            'storeId': store_id, 'date': day, 'partySize': party_size,
            'stockChecked': quantities is not None, 'availability': availability,
            'slotStatus': slot_status, 'availableTimes': available_times,
            'holdsInventory': False, 'bookingConfirmed': False, 'workflow': WORKFLOW,
            'checkedAt': datetime.now(ZoneInfo('Asia/Tokyo')).isoformat(),
            'notice': '穿搭偏好；指定門市、日期後才查當日庫存。所有查詢均不保留名額。'}

    @mcp.tool(annotations=READ, meta={'ui': {'visibility': ['app']}, 'openai/widgetAccessible': True})
    async def read_picker_options(store_id: str | None = None, day: str | None = None, party_size: int = 2) -> CallToolResult:
        """Refresh public catalog and optional dated stock for the outfit-picker UI. Read-only."""
        data = await options(store_id, day, party_size)
        return CallToolResult(content=[TextContent(type='text', text=data['notice'])], structuredContent=data)

    @mcp.tool(annotations=READ, meta={'ui': {'resourceUri': URI}})
    async def open_outfit_picker(store_id: str | None = None, day: str | None = None, party_size: int = 2) -> CallToolResult:
        """Open interactive outfit/belt cards for 1–3 guests. Optional store/day checks live stock.
        This is step 3 only. Original steps: 1 store/plan/party/roles; 2 date/JST time; 3 outfits;
        4 photography; 5 contact details; 6 summary confirmation. Never renumber or preselect missing fields.
        Images are already in the card: never search other shops or display substitute images.
        No drafts, reservations, quotes, payment or image generation. Plain structured choices remain usable without UI.
        """
        data = await options(store_id, day, party_size)
        return CallToolResult(content=[TextContent(type='text', text='互動選款體驗版已準備。' + data['notice'] + WORKFLOW)], structuredContent=data)
