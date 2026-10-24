"""Render installed preview assets after checking the current public catalog.

Reads JSON metadata only over HTTPS. Never downloads images, uses member tokens,
generates pictures, or changes bookings. stdin: {"selections": [{kimonoId, beltId}]}.
"""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import sys
import socket
import urllib.error
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

from public_catalog import ORIGIN, read_catalog

ASSETS = Path(__file__).resolve().parents[1] / 'assets/chat-previews'
MANIFEST_URL = ORIGIN + '/assets/chat-previews-v1/manifest.json'


def read_manifest():
    with urlopen(Request(MANIFEST_URL, headers={'Accept': 'application/json'}), timeout=15) as response:
        if response.url != MANIFEST_URL:
            raise ValueError('圖片目錄連線發生轉址，尚無法核對圖片。')
        body = response.read(1024 * 1024 + 1)
        if len(body) > 1024 * 1024:
            raise ValueError('圖片目錄格式不符。')
        return json.loads(body)


def render(selections, catalog, manifest, assets=ASSETS):
    if not isinstance(selections, list) or not 1 <= len(selections) <= 3:
        raise ValueError('每次請選1至3款。')
    if not catalog.get('ok'):
        raise ValueError('尚無法核對目前啟用款式；保留選擇並稍後再確認。')
    garments = {row['id']: row for row in catalog['items'] if row.get('isActive', True)}
    remote = {row['sourcePath']: row for row in manifest['images']}
    bundled = {row['sourcePath']: row for row in json.loads((assets / 'manifest.json').read_text())['images']}
    choices = []
    for number, selection in enumerate(selections, 1):
        if (not isinstance(selection, dict) or set(selection) - {'kimonoId', 'beltId'}
                or not isinstance(selection.get('kimonoId'), str)
                or not (selection.get('beltId') is None or isinstance(selection['beltId'], str))):
            raise ValueError('請使用當次查到的款式與腰帶，不能傳入網址或檔案路徑。')
        garment = garments.get(selection['kimonoId'])
        belt = selection.get('beltId')
        if garment is None:
            raise ValueError('此款式已停用或不在目前目錄。')
        if garment.get('gender') == 'MALE' and belt is not None:
            raise ValueError('男生和服沒有可選腰帶。')
        preview = next((row for row in garment.get('outfitPreviews', []) if row.get('beltId') == belt), None)
        if belt is not None and preview is None:
            raise ValueError('這組款式與腰帶沒有實際搭配圖。')
        source = (preview or {}).get('imageUrl') or garment.get('outfitPreviewUrl') or garment.get('imageUrl')
        parsed = urlparse(source or '')
        if parsed.netloc and parsed.netloc != 'www.jessicakylin.com':
            raise ValueError('圖片來源不屬於官網。')
        row = remote.get(parsed.path)
        local = bundled.get(parsed.path)
        customer = ORIGIN + '/try-on?' + urlencode({'plan': 'plan-classic', 'role': garment['gender'],
            'kimono': garment['id'], **({'belt': belt} if belt else {})})
        choice = {'number': number, 'kimonoId': garment['id'], 'beltId': belt,
            'name': garment['name'], 'beltName': (preview or {}).get('beltName'),
            'customerPageUrl': customer, 'previewOnly': True, 'imageAvailable': False}
        # A new/changed product must never silently show a stale packaged picture.
        if row and local and row['sha256'] == local['sha256'] and row['thumbnailPath'] == local['thumbnailPath']:
            thumbnail = row['thumbnailPath']
            if (not thumbnail.startswith('/assets/chat-previews-v1/') or '..' in thumbnail
                    or not thumbnail.endswith('.jpg')):
                raise ValueError('圖片檔名格式不符。')
            path = assets / Path(thumbnail).name
            if not path.is_symlink() and path.is_file():
                body = path.read_bytes()
                if len(body) <= 180000 and body[:3] == b'\xff\xd8\xff' and hashlib.sha256(body).hexdigest() == row['sha256']:
                    label = garment['name'] + ('＋' + choice['beltName'] if choice['beltName'] else '')
                    label = label.replace('\n', ' ').replace('[', '').replace(']', '')
                    choice.update(imageAvailable=True, localImagePath=str(path.resolve()),
                        markdown='![' + label + '](<' + str(path.resolve()) + '>)')
        if not choice['imageAvailable']:
            choice['message'] = '此搭配圖片尚未能在這裡顯示，請先查看同款官網搭配；不替換成其他款。'
        choices.append(choice)
    return {'choices': choices, 'holdsInventory': False, 'generatesImages': False,
        'renderInstruction': '在最終回覆逐張貼上choices中的markdown，編號與名稱一致。工具輸出不等於消費者已看到圖片。',
        'allImagesAvailable': all(row['imageAvailable'] for row in choices)}


def main():
    try:
        body = sys.stdin.buffer.read(8193)
        if len(body) > 8192:
            raise ValueError('選擇資料過大。')
        payload = json.loads(body)
        if not isinstance(payload, dict) or set(payload) != {'selections'}:
            raise ValueError('請提供selections選擇清單。')
        with ThreadPoolExecutor(max_workers=2) as pool:
            catalog = pool.submit(read_catalog, 'kimonos')
            manifest = pool.submit(read_manifest)
            result = render(payload['selections'], catalog.result(), manifest.result())
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result['allImagesAvailable'] else 2
    except Exception as exc:
        # Do not expose filesystem locations, network credentials, or exception traces.
        category = ('dns' if isinstance(exc, urllib.error.URLError) and isinstance(exc.reason, socket.gaierror)
            else 'http_' + str(exc.code) if isinstance(exc, urllib.error.HTTPError)
            else 'network' if isinstance(exc, urllib.error.URLError)
            else 'timeout' if isinstance(exc, (TimeoutError, socket.timeout)) else 'validation')
        print(json.dumps({'allImagesAvailable': False, 'error': '圖片尚未通過目前目錄與安裝圖檔核對；保留偏好並使用官網搭配頁確認。',
            'errorKind': category, 'customerPageUrl': ORIGIN + '/try-on', 'holdsInventory': False}, ensure_ascii=False))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
