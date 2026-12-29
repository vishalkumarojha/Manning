import json,tempfile,unittest
from pathlib import Path
from fastapi.testclient import TestClient
import httpx
from backend.main import create_app
from backend.llm import Model
class FakeModel:
    def status(self):return {'connected':True,'model':'test-model','endpoint':'mock'}
    def ask(self,msg,context):
        if msg.startswith('Draft'):return {'reply':'Draft using only provided skill: '+context['profile']['skills'],'actions':[]}
        if 'unsafe' in msg:return {'reply':'Proposals are reviewed','actions':[{'kind':'send_email','payload':{'to':'example@example.com'}},{'kind':'prepare_job','payload':{'job_id':'unknown','notes':'x'}}]}
        if 'remember' in msg:return {'reply':'Proposed memory','actions':[{'kind':'remember','payload':{'value':'Prefer remote roles'}}]}
        return {'reply':'I found '+str(len(context['jobs']))+' known jobs.','actions':[{'kind':'create_task','payload':{'title':'Review application','due':'2027-01-04'}}]}
class Offline:
    def status(self):return {'connected':False,'model':'offline'}
    def ask(self,*a):raise ConnectionError('offline')
JOB={'title':'Frontend Engineer Intern','company':'Example','location':'India Remote','description':'React JavaScript Git','url':'https://example.org/jobs/1'}
def scanner(src):return [{**JOB,'source':src['provider']}]
class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.path=Path(self.temp.name)/'workspace.db';self.app=create_app(self.path,model=FakeModel(),scanner=scanner,background=False);self.client=TestClient(self.app);self.client.__enter__()
    def tearDown(self):self.client.__exit__(None,None,None);self.temp.cleanup()
    def post(self,p,v):return self.client.post('/api'+p,json=v)
    def get(self,p):return self.client.get('/api'+p)
    def job(self):return self.post('/jobs',JOB).json()['job']
    def test_health_and_frontend(self):
        self.assertEqual(self.get('/health').json()['status'],'ok');self.assertEqual(self.client.get('/').status_code,200);self.assertEqual(self.client.get('/app.js').status_code,200)
    def test_dedupe(self):self.job();self.assertFalse(self.post('/jobs',JOB).json()['created']);self.assertEqual(len(self.get('/state').json()['jobs']),1)
    def test_recommendation(self):
        j=self.job();r=self.get('/recommendations').json()[0];self.assertEqual(r['job']['id'],j['id']);self.assertGreater(r['score'],50);self.assertTrue(r['reasons'])
    def test_feedback_affects_rank(self):
        self.job();old=self.get('/recommendations').json()[0]['score'];self.post('/preferences/feedback',{'term':'React','positive':False});self.assertLess(self.get('/recommendations').json()[0]['score'],old)
    def test_inbox_and_review(self):
        r=self.post('/import',{'messages':[{'subject':'Interview invitation','from':'HR','body':'Schedule interview','externalId':'mail1'}]});self.assertEqual(r.json()['messages'],1);a=self.get('/inbox/actions').json()[0];self.assertEqual(a['category'],'Interview');self.post('/inbox/'+a['message_id']+'/review',{});self.assertEqual(self.get('/inbox/actions').json(),[])
    def test_scan_flow(self):
        self.assertEqual(self.post('/sources',{'provider':'greenhouse','slug':'example','company':'Example'}).status_code,200);self.assertEqual(self.post('/scan',{}).json()['results'][0]['imported'],1);self.assertEqual(self.post('/scan',{}).json()['results'][0]['imported'],0)
    def test_approval_submission_full_flow(self):
        j=self.job();self.assertEqual(self.post('/jobs/'+j['id']+'/submission',{'receipt':'x'}).status_code,400)
        a=self.post('/proposals',{'kind':'prepare_job','payload':{'job_id':j['id'],'notes':'Truthful answers','documentIds':[]}}).json()
        self.assertEqual(self.get('/state').json()['jobs'][0]['status'],'Discovered')
        self.assertEqual(self.post('/approvals/'+a['id'],{'approve':True}).status_code,200)
        self.assertEqual(self.get('/state').json()['jobs'][0]['status'],'Approved')
        self.assertEqual(self.post('/jobs/'+j['id']+'/submission',{'receipt':''}).status_code,400)
        self.assertEqual(self.post('/jobs/'+j['id']+'/submission',{'receipt':'Employer confirmed'}).json()['status'],'Applied')
        self.assertEqual(self.post('/approvals/'+a['id'],{'approve':True}).status_code,400)
    def test_decline_no_mutation(self):
        a=self.post('/proposals',{'kind':'create_task','payload':{'title':'Task'}}).json();self.post('/approvals/'+a['id'],{'approve':False});self.assertEqual(self.get('/state').json()['tasks'],[])
    def test_chat_model_and_task_approval(self):
        self.job();r=self.post('/chat',{'message':'Create task'}).json();self.assertEqual(r['mode'],'LLM');self.assertIn('1 known jobs',r['reply']);a=r['proposals'][0];self.assertEqual(self.get('/state').json()['tasks'],[]);self.post('/approvals/'+a['id'],{'approve':True});t=self.get('/state').json()['tasks'][0];self.assertEqual(t['title'],'Review application');self.post('/tasks/'+t['id']+'/toggle',{});self.assertTrue(self.get('/state').json()['tasks'][0]['done'])
    def test_chat_memory_persists(self):
        a=self.post('/chat',{'message':'remember remote'}).json()['proposals'][0];self.post('/approvals/'+a['id'],{'approve':True});self.assertEqual(self.get('/state').json()['memories'][0]['value'],'Prefer remote roles');self.assertEqual(len(self.get('/state').json()['chats']),2)
        reloaded=create_app(self.path,model=FakeModel(),background=False);self.assertEqual(reloaded.state.db.read()['memories'][0]['value'],'Prefer remote roles')
    def test_prompt_injection_invalid_action(self):self.assertEqual(self.post('/chat',{'message':'unsafe'}).json()['proposals'],[])
    def test_calendar_proposal(self):
        a=self.post('/proposals',{'kind':'create_event','payload':{'title':'Interview','start':'2027-01-03T14:00:00Z','end':'2027-01-03T15:00:00Z'}}).json();self.assertEqual(self.get('/state').json()['events'],[]);self.post('/approvals/'+a['id'],{'approve':True});self.assertEqual(self.get('/state').json()['events'][0]['title'],'Interview')
    def test_document_real_upload_and_download(self):
        r=self.client.post('/api/documents',files={'file':('resume.txt',b'actual file','text/plain')});self.assertEqual(r.status_code,200);d=r.json();self.assertEqual(self.get('/documents/'+d['id']).content,b'actual file')
    def test_import_atomic(self):
        self.assertEqual(self.post('/import',{'jobs':[JOB,{'title':'oops'}]}).status_code,400);self.assertEqual(self.get('/state').json()['jobs'],[])
    def test_unsafe_url(self):self.assertEqual(self.post('/jobs',{**JOB,'url':'javascript:alert(1)'}).status_code,400)
    def test_cross_origin_denied(self):self.assertEqual(self.client.post('/api/jobs',json=JOB,headers={'Origin':'https://evil.example'}).status_code,403)
    def test_draft(self):
        j=self.job();r=self.post('/jobs/'+j['id']+'/draft',{});self.assertEqual(r.status_code,200);self.assertTrue(r.json()['needs_review']);self.assertIn('React',r.json()['draft'])
    def test_google_connection_truthful(self):self.assertTrue(self.get('/integrations').json()['google']['requires_local_oauth'])
    def test_offline_fallback_disclosed(self):
        c=TestClient(create_app(Path(self.temp.name)/'offline.db',model=Offline(),background=False));r=c.post('/api/chat',json={'message':'Create task: test offline'}).json();self.assertEqual(r['mode'],'local rules');self.assertEqual(len(r['proposals']),1)
    def test_autoscan_toggle(self):self.assertTrue(self.client.put('/api/autoscan',json={'enabled':True}).json()['enabled'])
    def test_model_adapter_actual_http_shape(self):
        def mock(request):
            if request.url.path.endswith('/models'):return httpx.Response(200,json={'data':[{'id':'test'}]})
            p=json.loads(request.content);self.assertEqual(p['model'],'test');self.assertIn('context',json.loads(p['messages'][1]['content']));return httpx.Response(200,json={'choices':[{'message':{'content':json.dumps({'reply':'real adapter round trip','actions':[]})}}]})
        m=Model(base='http://127.0.0.1:11434/v1',model='test',client=httpx.Client(transport=httpx.MockTransport(mock)));self.assertTrue(m.status()['connected']);self.assertEqual(m.ask('Hello',{'profile':{}})['reply'],'real adapter round trip')
if __name__=='__main__':unittest.main()
