import unittest,tempfile,uuid,json
from pathlib import Path
import httpx
from fastapi.testclient import TestClient
from backend.main import create_app
from backend.cloud import CloudStore
from backend.workflows import extract_meeting
from backend.store import default_state
class Model:
    def status(self):return {'connected':False}
    def ask(self,*a):raise RuntimeError('offline')
JOB={'title':'Frontend Engineer Intern','company':'Example','location':'Remote India','description':'React JavaScript Git internship','applicationEmail':'jobs@example.org','url':'https://example.org/job'}
class V3Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.sent=[];self.events=[]
        def mailer(payload,docs):self.sent.append((payload,docs));return {'id':'gmail-confirmed-123'}
        def publisher(event):self.events.append(event);return {'id':'google-event-123'}
        self.c=TestClient(create_app(Path(self.tmp.name)/'data.db',model=Model(),scanner=lambda _: [JOB],background=False,mailer=mailer,calendar_writer=publisher))
    def tearDown(self):self.c.close();self.tmp.cleanup()
    def post(self,path,v):return self.c.post('/api'+path,json=v)
    def get(self,path):return self.c.get('/api'+path)
    def approve(self,kind,p):
        a=self.post('/proposals',{'kind':kind,'payload':p}).json()
        self.assertIn('id',a,a);r=self.post('/approvals/'+a['id'],{'approve':True});self.assertEqual(r.status_code,200);return a
    def test_automation_inbox_and_ranked_jobs_is_idempotent(self):
        self.post('/sources',{'provider':'greenhouse','slug':'example','company':'Example'})
        self.post('/import',{'messages':[{'subject':'Coding assessment','deadline':'2027-01-04','body':'Complete test','externalId':'a1'}]})
        r=self.post('/automation/run',{'scan':True}).json();self.assertEqual(r['job_proposals'],1,r);self.assertEqual(r['inbox_proposals'],1)
        r=self.post('/automation/run',{'scan':True}).json();self.assertEqual(r['job_proposals']+r['inbox_proposals'],0)
        proposals=self.get('/state').json()['approvals'];self.assertEqual(len(proposals),2);self.assertEqual(self.get('/state').json()['tasks'],[])
        task=next(a for a in proposals if a['kind']=='create_task');self.post('/approvals/'+task['id'],{'approve':True});self.assertEqual(self.get('/today').json()['tasks'][0]['due'],'2027-01-04')
    def test_meeting_import_proposal_with_join_link_and_ics(self):
        self.post('/import',{'messages':[{'subject':'Interview invitation','event_start':'2027-01-04T10:00:00+05:30','event_end':'2027-01-04T10:30:00+05:30','body':'Join https://meet.google.com/abc-def-ghi','externalId':'m1'}]})
        self.post('/automation/run',{'scan':False});a=self.get('/state').json()['approvals'][0];self.assertEqual(a['kind'],'create_event');self.assertEqual(a['payload']['meetingUrl'],'https://meet.google.com/abc-def-ghi')
        self.post('/approvals/'+a['id'],{'approve':True});event=self.get('/state').json()['events'][0]
        r=self.get('/events/'+event['id']+'/ics');self.assertEqual(r.status_code,200);self.assertIn('URL:https://meet.google.com/abc-def-ghi',r.text);self.assertIn('DTSTART:20270104T043000Z',r.text)
        self.assertEqual(self.post('/events/'+event['id']+'/publish',{}).json()['googleEventId'],'google-event-123');self.assertEqual(self.post('/events/'+event['id']+'/publish',{}).status_code,400);self.assertEqual(len(self.events),1)
    def test_no_unapproved_email_and_single_delivery(self):
        j=self.post('/jobs',JOB).json()['job'];doc=self.c.post('/api/documents',files={'file':('resume.txt',b'Test resume','text/plain')}).json()
        self.assertEqual(self.post('/proposals',{'kind':'send_application_email','payload':{'job_id':j['id'],'to':'jobs@example.org','subject':'Application','body':'Hello'}}).status_code,400)
        self.approve('prepare_job',{'job_id':j['id'],'notes':'Draft','documentIds':[doc['id']]})
        self.assertEqual(self.post('/proposals',{'kind':'send_application_email','payload':{'job_id':j['id'],'to':'different@example.org','subject':'Application','body':'Hello'}}).status_code,400)
        a=self.post('/proposals',{'kind':'send_application_email','payload':{'job_id':j['id'],'to':'jobs@example.org','subject':'Application','body':'Hello'}}).json()
        self.assertEqual(self.post('/approvals/'+a['id']+'/send-email',{}).status_code,400);self.assertEqual(len(self.sent),0)
        self.post('/approvals/'+a['id'],{'approve':True});self.assertEqual(self.post('/approvals/'+a['id']+'/send-email',{}).json()['status'],'Applied');self.assertEqual(len(self.sent),1);self.assertEqual(self.sent[0][1][0][1],b'Test resume')
        self.assertEqual(self.post('/approvals/'+a['id']+'/send-email',{}).status_code,400);self.assertEqual(len(self.sent),1)
    def test_untrusted_links(self):self.assertEqual(extract_meeting('https://meet.google.com.evil.test/abc'),'');self.assertEqual(self.post('/proposals',{'kind':'create_event','payload':{'title':'Interview','start':'2027-01-01T10:00:00Z','meetingUrl':'javascript:alert(1)'}}).status_code,400)
    def test_mobile_assets(self):
        for url in ['/manifest.webmanifest','/sw.js','/icon-192.png','/icon-512.png']:
            self.assertEqual(self.c.get(url).status_code,200,url)
        self.assertEqual(self.c.get('/manifest.webmanifest').json()['display'],'standalone')
class SupabaseFixture:
    def __init__(self):self.users={'token-one':str(uuid.uuid4()),'token-two':str(uuid.uuid4())};self.rows={};self.objects={};self.conflict=True
    def __call__(self,req):
        tok=req.headers.get('authorization','').removeprefix('Bearer ');user=self.users.get(tok);path=req.url.path
        if path=='/auth/v1/token':return httpx.Response(200,json={'access_token':'token-one','refresh_token':'refresh','expires_in':3600})
        if path=='/auth/v1/user':return httpx.Response(200,json={'id':user}) if user else httpx.Response(401,json={})
        if not user:return httpx.Response(401,json={})
        if path=='/rest/v1/manning_workspaces':
            if req.method=='GET':
                self.assert_user(req,user);return httpx.Response(200,json=[self.rows[user]] if user in self.rows else [])
            b=json.loads(req.content)
            if req.method=='POST':
                assert b['user_id']==user;self.rows.setdefault(user,{'data':b['data'],'revision':b['revision']});return httpx.Response(201)
            self.assert_user(req,user)
            if self.conflict:self.conflict=False;return httpx.Response(200,json=[])
            assert req.url.params['revision']=='eq.'+str(self.rows[user]['revision'])
            self.rows[user]={'data':b['data'],'revision':b['revision']};return httpx.Response(200,json=[self.rows[user]])
        if '/storage/v1/object/' in path:
            assert '/'+user+'/' in path;k=path.split('/')[-1]
            if req.method=='POST':self.objects[(user,k)]=req.content;return httpx.Response(200)
            return httpx.Response(200,content=self.objects[(user,k)]) if (user,k) in self.objects else httpx.Response(404)
        return httpx.Response(404)
    def assert_user(self,req,user):assert req.url.params['user_id']=='eq.'+user
class CloudTests(unittest.TestCase):
    def setUp(self):
        self.fixture=SupabaseFixture();store=CloudStore('https://test.supabase.co','sb_publishable_fixture',client=httpx.Client(transport=httpx.MockTransport(self.fixture)));self.app=create_app(model=Model(),cloud_store=store,background=False);self.c=TestClient(self.app,base_url='https://testserver')
    def headers(self,t='token-one'):return {'Authorization':'Bearer '+t}
    def post(self,path,v,t='token-one'):return self.c.post('/api'+path,json=v,headers=self.headers(t))
    def get(self,path,t='token-one'):return self.c.get('/api'+path,headers=self.headers(t))
    def test_auth_cookies_and_unauthenticated_blocked(self):
        self.assertEqual(self.c.get('/api/state').status_code,401);self.assertEqual(self.c.get('/api/health').json()['database'],'supabase')
        r=self.c.post('/api/auth/login',json={'email':'test@example.org','password':'fixture'});self.assertIn('HttpOnly',r.headers['set-cookie']);self.assertIn('Secure',r.headers['set-cookie']);self.assertEqual(self.c.get('/api/state').status_code,200)
    def test_workspace_snapshot_matches_existing_routes_and_is_private(self):
        self.assertEqual(self.c.get('/api/workspace').status_code,401)
        self.post('/jobs',JOB)
        response=self.get('/workspace')
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.headers['cache-control'],'no-store')
        snapshot=response.json()
        self.assertEqual(snapshot['state'],self.get('/state').json())
        for key,path in [('recommendations','/recommendations'),('inbox','/inbox/actions'),('today','/today'),('planner','/planner'),('integrations','/integrations')]:
            self.assertEqual(snapshot[key],self.get(path).json())
        self.assertEqual(self.get('/workspace','token-two').json()['state']['jobs'],[])
    def test_cloud_isolation_and_concurrency_retry(self):
        self.post('/jobs',JOB);self.assertEqual(len(self.get('/state').json()['jobs']),1);self.assertEqual(self.get('/state','token-two').json()['jobs'],[])
        self.assertEqual(self.get('/state','invalid').status_code,401);self.assertEqual(self.c.post('/api/jobs',json=JOB,headers={**self.headers(),'Origin':'https://evil.example'}).status_code,403)
    def test_cloud_vault_file_isolation(self):
        r=self.c.post('/api/documents',files={'file':('resume.txt',b'private','text/plain')},headers=self.headers());self.assertEqual(r.status_code,200,r.text);id=r.json()['id'];self.assertEqual(self.get('/documents/'+id).content,b'private');self.assertEqual(self.get('/documents/'+id,'token-two').status_code,400)
    def test_mobile_cloud_approved_email_worker_claim(self):
        j=self.post('/jobs',JOB).json()['job'];a=self.post('/proposals',{'kind':'prepare_job','payload':{'job_id':j['id'],'notes':'Draft'}}).json();self.post('/approvals/'+a['id'],{'approve':True})
        a=self.post('/proposals',{'kind':'send_application_email','payload':{'job_id':j['id'],'to':'jobs@example.org','subject':'Apply','body':'Contents'}}).json();self.post('/approvals/'+a['id'],{'approve':True});self.post('/approvals/'+a['id']+'/send-email',{})
        self.assertEqual(self.post('/worker/claim',{'mail':True},'token-two').json()['kind'],None)
        claim=self.post('/worker/claim',{'mail':True}).json();self.assertEqual(claim['kind'],'mail');self.assertEqual(self.post('/worker/claim',{'mail':True}).json()['kind'],None)
        result=self.post('/worker/result',{'kind':'mail','id':a['id'],'claim':claim['claim'],'ok':True,'provider_id':'real-fixture-id'});self.assertEqual(result.status_code,200,result.text);self.assertEqual(self.get('/state').json()['jobs'][0]['status'],'Applied')
if __name__=='__main__':unittest.main()
