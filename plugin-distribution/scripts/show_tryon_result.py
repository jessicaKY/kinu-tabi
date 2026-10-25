"""Export only an existing MCP native image block for a final Markdown reply.
This client cannot upload, generate, rotate tokens, or call website private APIs.
"""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.request import Request, urlopen
from urllib.parse import urlparse
from member_headers import authorization, ENDPOINT, ROOT

class ResultUnavailable(ValueError):
    pass

def result_metadata(result, job_id):
    if result.get('isError'):
        raise ResultUnavailable('讀取既有結果失敗，未重新生成。')
    blocks=result.get('content',[])
    records=[]
    for block in blocks:
        if block.get('type')=='text':
            try:records.append(json.loads(block['text']))
            except (ValueError,KeyError):pass
    records.insert(0,result.get('structuredContent'))
    job=next((item for item in records if isinstance(item,dict)and item.get('jobId')==job_id),None)
    if not job or job.get('status')!='SUCCEEDED':
        raise ResultUnavailable('任務尚未成功或結果已不可用；不重新生成。')
    return job

def browser_delivery(job):
    url=job.get('imageUrl','')
    parsed=urlparse(url)
    if (parsed.scheme!='https' or parsed.netloc not in ('www.jessicakylin.com','43.213.13.28')
        or parsed.path!='/api/try-on/media/result/'+job['jobId'] or parsed.fragment):
        raise ResultUnavailable('沒有可使用的官方結果網址；請只重新查詢同一 jobId。')
    return {'jobId':job['jobId'],'status':'SUCCEEDED','deliveryConfirmed':False,
            'resultExpiresAt':job.get('resultExpiresAt',job.get('expiresAt')),
            'imageUrlExpiresAt':job.get('imageUrlExpiresAt'),'browserUrl':url,
            'generationCalls':0,'instruction':'內嵌失敗即在內建瀏覽器開啟 browserUrl，確認圖片載入；勿重複生成。連結過期僅重取同一 jobId。'}

def export_image(result, job_id, output_dir):
    job=result_metadata(result,job_id)
    blocks=result.get('content',[])
    images=[block for block in blocks if block.get('type')=='image']
    if len(images)!=1:
        raise ResultUnavailable('未取得一張可顯示的原生圖片，不能宣稱已展示；不重新生成。')
    image=images[0]
    mime=image.get('mimeType')
    if mime not in ['image/png','image/jpeg']:
        raise ResultUnavailable('結果圖片格式不支援。')
    data=base64.b64decode(image.get('data',''),validate=True)
    if not data or len(data)>7*1024*1024:
        raise ResultUnavailable('圖片為空或超過大小上限。')
    if mime=='image/png' and not data.startswith(b'\x89PNG\r\n\x1a\n'):
        raise ResultUnavailable('圖片內容與PNG格式不符。')
    if mime=='image/jpeg' and not data.startswith(b'\xff\xd8\xff'):
        raise ResultUnavailable('圖片內容與JPEG格式不符。')
    folder=output_dir.expanduser().resolve();folder.mkdir(parents=True,exist_ok=True)
    target=folder/(job_id+('.png'if mime=='image/png'else'.jpg'))
    fd,temporary=tempfile.mkstemp(prefix='.kinu-result-',dir=folder)
    try:
        with os.fdopen(fd,'wb')as stream:stream.write(data)
        os.chmod(temporary,0o600);os.replace(temporary,target)
    finally:Path(temporary).unlink(missing_ok=True)
    return {'jobId':job_id,'status':'SUCCEEDED','source':'existing MCP native image',
            'path':str(target),'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest(),
            'resultExpiresAt':job.get('resultExpiresAt',job.get('expiresAt')),
            'imageUrlExpiresAt':job.get('imageUrlExpiresAt'),'deliveryConfirmed':False,'generationCalls':0,
            'markdown':'![KINU TABI 官網 Google 試穿結果](<'+str(target)+'>)'}

def read_result(job_id,root=ROOT,include_image=True):
    if not re.fullmatch(r'[0-9a-f]{32}',job_id):
        raise ResultUnavailable('jobId格式不符。')
    header=authorization(root)
    session=None
    def rpc(method,params,request_id):
        nonlocal session
        headers={'Authorization':header,'Content-Type':'application/json','Accept':'application/json, text/event-stream'}
        if session:headers['Mcp-Session-Id']=session
        req=Request(ENDPOINT,data=json.dumps({'jsonrpc':'2.0','id':request_id,'method':method,'params':params}).encode(),headers=headers)
        with urlopen(req,timeout=35)as response:
            raw=response.read(11*1024*1024);kind=response.headers.get('Content-Type','');session=response.headers.get('Mcp-Session-Id')or session
        if 'text/event-stream'in kind:
            values=[json.loads(line[5:].strip())for line in raw.decode().splitlines()if line.startswith('data:')]
            payload=next((v for v in values if v.get('id')==request_id),{})
        else:payload=json.loads(raw)
        if 'error'in payload or 'result'not in payload:
            raise ResultUnavailable('會員 MCP 未成功回傳結果；停止讀取，不重新生成。')
        return payload['result']
    rpc('initialize',{'protocolVersion':'2025-03-26','capabilities':{},'clientInfo':{'name':'kinu-native-result-display','version':'2.0.2'}},1)
    return rpc('tools/call',{'name':'get_try_on_result','arguments':{'job_id':job_id,'include_image':include_image}},2)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--job-id',required=True)
    parser.add_argument('--output-dir',type=Path,default=Path.cwd()/'output/kinu-tabi-tryon')
    parser.add_argument('--link-only',action='store_true',help='Refresh only this existing job link for browser fallback.')
    args=parser.parse_args()
    try:
        result=read_result(args.job_id,include_image=not args.link_only)
        job=result_metadata(result,args.job_id)
        if args.link_only:
            value=browser_delivery(job)
        else:
            try:value=export_image(result,args.job_id,args.output_dir)
            except (ResultUnavailable,ValueError):value=browser_delivery(job)
        print(json.dumps(value,ensure_ascii=False))
    except Exception as error:
        # Never echo signed URLs, Authorization, or the full server response.
        message=str(error)if isinstance(error,ResultUnavailable)else '讀取失敗（'+type(error).__name__+'），沒有重新生成。'
        raise SystemExit(message)from None
