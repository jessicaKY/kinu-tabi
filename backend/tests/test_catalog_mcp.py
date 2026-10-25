import base64,hashlib,json,unittest,os
import httpx
from starlette.testclient import TestClient
from app.mcp_server import build_app

JPEG=b'\xff\xd8\xff'+b'fixture-image'
class CatalogTests(unittest.TestCase):
 def setUp(self):
  os.environ['MCP_ALLOWED_HOSTS']='testserver'
  self.calls=[];self.fail_image=False
  def handle(request):
   self.calls.append((request.url.host,request.url.path,request.headers.get('authorization')))
   path=request.url.path
   if path=='/api/kimonos':return httpx.Response(200,json={'data':[{'id':'f1','name':'女款一','gender':'FEMALE','outfitPreviewUrl':'https://www.jessicakylin.com/assets/F1.png','outfitPreviews':[{'beltId':None,'beltName':'基本腰帶','imageUrl':'https://www.jessicakylin.com/assets/F1.png'}]},{'id':'m1','name':'男款一','gender':'MALE','outfitPreviewUrl':'https://www.jessicakylin.com/assets/M1.png'}]})
   if path=='/assets/chat-previews-v1/manifest.json':return httpx.Response(200,json={'images':[{'sourcePath':'/assets/'+n+'.png','thumbnailPath':'/assets/chat-previews-v1/'+n+'.jpg','sha256':hashlib.sha256(JPEG).hexdigest()} for n in ['F1','M1']]})
   if path.startswith('/assets/chat-previews-v1/'):
    if self.fail_image:return httpx.Response(503)
    return httpx.Response(200,content=JPEG,headers={'content-type':'image/jpeg'})
   raise AssertionError('Unexpected request '+path)
  self.app=build_app('https://private-api.invalid',httpx.MockTransport(handle))
 def rpc(self,client,name,args):
  r=client.post('/catalog/mcp',headers={'Accept':'application/json, text/event-stream'},json={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':name,'arguments':args}})
  self.assertEqual(r.status_code,200,r.text);return r.json()['result']
 def test_native_images_and_matching_labels(self):
  with TestClient(self.app) as c:
   r=self.rpc(c,'get_catalog_images',{'selections':[{'kimonoId':'f1','beltId':None},{'kimonoId':'m1'}]})
   self.assertFalse(r.get('isError',False));self.assertEqual([x['type'] for x in r['content']],['text','image','text','image'])
   self.assertEqual(base64.b64decode(r['content'][1]['data']),JPEG)
   choices=r['structuredContent']['choices'];self.assertEqual([x['name'] for x in choices],['女款一','男款一']);self.assertIn('kimono=f1',choices[0]['customerPageUrl'])
   self.assertTrue(all(host=='www.jessicakylin.com' and auth is None for host,path,auth in self.calls))
 def test_no_private_tools_or_auth_bypass(self):
  with TestClient(self.app) as c:
   r=self.rpc(c,'create_booking_draft',{})
   self.assertTrue(r.get('isError') or r.get('error'))
   self.assertEqual(c.post('/mcp').status_code,401)
   self.assertEqual(self.calls,[])
 def test_rejects_user_urls_wrong_belts_and_excess_images(self):
  with TestClient(self.app) as c:
   for selections in [[{'kimonoId':'f1','url':'https://evil.invalid'}],[{'kimonoId':'m1','beltId':'belt'}],[{'kimonoId':'f1','beltId':'not-paired'}],[{'kimonoId':'missing'}],[],[{'kimonoId':'f1'}]*4]:
    self.assertTrue(self.rpc(c,'get_catalog_images',{'selections':selections})['isError'])
 def test_image_failure_keeps_actual_choice_and_customer_link(self):
  self.fail_image=True
  with TestClient(self.app) as c:
   r=self.rpc(c,'get_catalog_images',{'selections':[{'kimonoId':'f1'}]})
   self.assertFalse(r['structuredContent']['choices'][0]['imageAvailable']);self.assertIn('kimono=f1',r['structuredContent']['choices'][0]['customerPageUrl'])
if __name__=='__main__':unittest.main()
