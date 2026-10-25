import unittest
import httpx
from starlette.testclient import TestClient
from app.mcp_server import build_app
import production_server as prod

class ProductionComposition(unittest.TestCase):
    def test_public_picker_keeps_original_member_auth_and_tools(self):
        def backend(req):
            if req.url.path=='/api/mcp/ping':return httpx.Response(200,json={'data':{'tryOnAvailable':False}})
            return httpx.Response(404,json={})
        prod.member_app=build_app(transport=httpx.MockTransport(backend))
        prod.app.routes[-1].app=prod.member_app
        headers={'Accept':'application/json, text/event-stream'}
        query={'jsonrpc':'2.0','id':1,'method':'tools/list','params':{}}
        with TestClient(prod.app) as c:
            self.assertEqual(c.post('/mcp',headers=headers,json=query).status_code,401)
            public=c.post('/catalog/mcp',headers=headers,json=query)
            self.assertEqual(public.status_code,200)
            names={x['name'] for x in public.json()['result']['tools']}
            self.assertTrue({'start_outfit_selection','wait_for_outfit_selection','get_catalog_images'}<=names)
            self.assertNotIn('create_booking_draft',names)
            valid={**headers,'Authorization':'Bearer '+'ktm_'+'x'*43}
            member=c.post('/mcp',headers=valid,json=query)
            self.assertEqual(member.status_code,200,member.text)
            member_names={x['name'] for x in member.json()['result']['tools']}
            self.assertTrue({'connection_status','create_try_on','create_booking_draft','get_inventory','get_availability'}<=member_names,member_names)
            health=c.get('/health').json()
            self.assertEqual(health['version'],'2.0.0')
            self.assertEqual(health['mcpEndpoint'],'/catalog/mcp')
            self.assertEqual(health['deploymentScope'],'production')
            self.assertIn('2.0.0',c.get('/').text)
            self.assertNotIn('2.0.0-rc.1',c.get('/ui').text)
            print({'publicTools':len(names),'memberTools':len(member_names),'memberAuthPreserved':True})
if __name__=='__main__':unittest.main()
