"""Anonymous, read-only public outfit previews. No member APIs or user URLs."""
import base64
import json
import os
from urllib.parse import urlparse,urlencode
import httpx
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult,ImageContent,TextContent,ToolAnnotations

ORIGIN='https://www.jessicakylin.com'
READ=ToolAnnotations(readOnlyHint=True,destructiveHint=False,idempotentHint=True,openWorldHint=False)


def build_catalog_app(transport=None):
    mcp=MCPServer('KINU TABI 公開款式圖片',version='1.0.0',instructions='Display the returned native images with their matching numbers and names. These are existing outfit previews, not generated images or proof of stock. Never recreate remote Markdown images when native image content is available.')

    async def get_impl(path, binary=False):
        async with httpx.AsyncClient(base_url=ORIGIN,transport=transport,timeout=15,follow_redirects=False,trust_env=False) as client:
            async with client.stream('GET',path,headers={'Accept':'image/jpeg' if binary else 'application/json'}) as r:
                if r.status_code!=200:raise ToolError('公開圖片來源暫時無法讀取，請使用回傳的官網搭配連結。')
                body=bytearray()
                async for chunk in r.aiter_bytes():
                    body.extend(chunk)
                    if len(body)>(180000 if binary else 1024*1024):raise ToolError('公開預覽超過大小限制。')
                if binary:
                    if r.headers.get('content-type','').split(';')[0]!='image/jpeg' or body[:3]!=b'\xff\xd8\xff':raise ToolError('公開預覽格式不符。')
                    return bytes(body)
                try:return json.loads(body)
                except ValueError:raise ToolError('公開目錄格式不符。') from None

    async def get(path,binary=False):
        try:return await get_impl(path,binary)
        except httpx.HTTPError:raise ToolError('公開圖片服務暫時無法連線，請使用官網搭配連結。') from None

    @mcp.tool(annotations=READ)
    async def get_catalog_images(selections:list[dict]) -> CallToolResult:
        """Show 1–3 actual outfit previews as native image content, not remote Markdown URLs.
        Each selection must contain kimonoId and optional beltId (null for basic belt and men).
        Use IDs from the current public catalog/stock results. No member token, generation or reservation.
        Responses keep each native image next to its exact number, name and customerPageUrl.
        """
        if not 1<=len(selections)<=3:raise ToolError('每次請選1至3張圖片。')
        if any(not isinstance(x,dict) or set(x)-{'kimonoId','beltId'} or not isinstance(x.get('kimonoId'),str) or not (x.get('beltId') is None or isinstance(x['beltId'],str)) for x in selections):raise ToolError('請提供目錄中的款式與腰帶ID，不接受圖片網址。')
        catalog=await get('/api/kimonos');manifest=await get('/assets/chat-previews-v1/manifest.json')
        garments={x['id']:x for x in catalog['data']}
        images={x['sourcePath']:x for x in manifest['images']}
        choices=[];contents=[]
        for number,selection in enumerate(selections,1):
            garment=garments.get(selection['kimonoId']);belt=selection.get('beltId')
            if garment is None:raise ToolError('此款式已停用或不在公開目錄。')
            if garment.get('gender')=='MALE' and belt is not None:raise ToolError('男生和服不提供可選腰帶。')
            preview=next((x for x in garment.get('outfitPreviews',[]) if x.get('beltId')==belt),None)
            if belt is not None and preview is None:raise ToolError('沒有這組和服與腰帶的實際搭配圖。')
            url=(preview or {}).get('imageUrl') or garment.get('outfitPreviewUrl') or garment.get('imageUrl')
            parsed=urlparse(url or '')
            if parsed.netloc and parsed.netloc!='www.jessicakylin.com':raise ToolError('款式圖片不屬於正式官網。')
            image=images.get(parsed.path)
            if image is None:raise ToolError('這組搭配尚未提供聊天縮圖，請使用官網搭配頁。')
            path=image['thumbnailPath']
            if not path.startswith('/assets/chat-previews-v1/') or '..' in path or not path.endswith('.jpg'):raise ToolError('縮圖來源不符。')
            customer=ORIGIN+'/try-on?'+urlencode({'plan':'plan-classic','role':garment['gender'],'kimono':garment['id'],**({'belt':belt} if belt else {})})
            choice={'number':number,'kimonoId':garment['id'],'beltId':belt,'name':garment['name'],'beltName':(preview or {}).get('beltName'),'customerPageUrl':customer,'previewOnly':True}
            # Preserve useful name/link text if an individual image fails; other images still return.
            try:
                body=await get(path,True)
                import hashlib
                if hashlib.sha256(body).hexdigest()!=image['sha256']:raise ToolError('縮圖內容校驗不符。')
                choice['imageAvailable']=True
                contents.append(TextContent(type='text',text=json.dumps(choice,ensure_ascii=False)))
                contents.append(ImageContent(type='image',data=base64.b64encode(body).decode(),mimeType='image/jpeg'))
            except ToolError as exc:
                choice.update(imageAvailable=False,message=str(exc));contents.append(TextContent(type='text',text=json.dumps(choice,ensure_ascii=False)))
            choices.append(choice)
        return CallToolResult(content=contents,structuredContent={'choices':choices,'holdsInventory':False,'generatesImages':False})

    return mcp.streamable_http_app(json_response=True,stateless_http=True,max_request_body_size=8192,
      transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=True,
      allowed_hosts=os.environ.get('MCP_ALLOWED_HOSTS','127.0.0.1:*,localhost:*,mcp-server:*,testserver').split(','),
      allowed_origins=['http://127.0.0.1:*','http://localhost:*']))
