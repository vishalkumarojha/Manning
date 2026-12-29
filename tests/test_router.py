import json,os,unittest
from unittest.mock import patch
import httpx
from backend.llm import Model,QWEN,GLM,route,FREE_MODELS
class RouterTests(unittest.TestCase):
    def model(self,handler):
        with patch.dict(os.environ,{'MANNING_LLM_PROVIDER':'openrouter-free','MANNING_ALLOW_REMOTE_MODEL':'1'}):
            return Model(key='fixture',client=httpx.Client(transport=httpx.MockTransport(handler)))
    def test_personal_model_failover_and_privacy(self):
        calls=[]
        def handler(req):
            if req.url.path.endswith('/key'):return httpx.Response(200,json={'data':{'free_model_daily_requests':{'remaining':40,'used':10}}})
            p=json.loads(req.content);calls.append(p)
            if len(calls)==1:return httpx.Response(503)
            return httpx.Response(200,json={'choices':[{'message':{'content':'{"reply":"ok","actions":[]}'}}]})
        out=self.model(handler).ask('Plan my calendar',{'profile':{'email':'fake@example.test'}})
        self.assertEqual(out['reply'],'ok')
        self.assertEqual([x['model'] for x in calls],[QWEN,GLM])
        self.assertTrue(all(x['provider']['zdr'] and x['model'] in FREE_MODELS for x in calls))
        self.assertNotIn('fake@example.test',str(calls))
    def test_quota(self):
        def handler(req):
            self.assertTrue(req.url.path.endswith('/key'))
            return httpx.Response(200,json={'data':{'free_model_daily_requests':{'remaining':0,'used':50}}})
        with self.assertRaises(ValueError):self.model(handler).ask('Plan',{})
    def test_public_routes(self):
        self.assertTrue(route('simple',True)[0].endswith(':free'))
