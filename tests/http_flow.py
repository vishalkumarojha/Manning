"""Socket-level acceptance flow with a real local Uvicorn HTTP server and mock model endpoint."""
import json, os, subprocess, sys, tempfile, threading, time, urllib.request
from pathlib import Path
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
class MockLLM(BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def output(self,data):
        raw=json.dumps(data).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
    def do_GET(self):self.output({'data':[{'id':'fixture-model'}]})
    def do_POST(self):
        p=json.loads(self.rfile.read(int(self.headers['Content-Length'])));assert p['model']=='fixture-model'
        self.output({'choices':[{'message':{'content':json.dumps({'reply':'Fixture model proposed a task after receiving workspace context.','actions':[{'kind':'create_task','payload':{'title':'Follow up on selected role'}}]})}}]})
def call(base,path,data=None,method=None):
    r=urllib.request.Request(base+path,data=json.dumps(data).encode() if data is not None else None,headers={'Content-Type':'application/json'},method=method)
    with urllib.request.urlopen(r,timeout=8) as response:return json.load(response)
def main():
    import socket
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    model=ThreadingHTTPServer(('127.0.0.1',0),MockLLM);threading.Thread(target=model.serve_forever,daemon=True).start()
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(__file__).resolve().parents[1];env={**os.environ,'MANNING_DB':str(Path(tmp)/'workspace.db'),'MANNING_LLM_BASE':f'http://127.0.0.1:{model.server_port}/v1','MANNING_LLM_MODEL':'fixture-model'}
        proc=subprocess.Popen([sys.executable,'-m','uvicorn','backend.main:app','--host','127.0.0.1','--port',str(port)],cwd=root,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        base=f'http://127.0.0.1:{port}'
        try:
            for _ in range(60):
                try:assert call(base,'/api/health')['status']=='ok';break
                except Exception:time.sleep(.1)
            else:raise RuntimeError('Server did not start')
            assert call(base,'/api/model')['connected']
            j=call(base,'/api/jobs',{'title':'Frontend Intern','company':'Fixture Employer','description':'React Git','location':'India Remote'})['job']
            assert call(base,'/api/recommendations')[0]['job']['id']==j['id']
            call(base,'/api/import',{'messages':[{'subject':'Interview invitation','body':'Interview for your application','from':'Fixture recruiter','externalId':'fixture-1'}]})
            assert call(base,'/api/inbox/actions')[0]['category']=='Interview'
            chat=call(base,'/api/chat',{'message':'What should I do?'})
            assert chat['mode']=='LLM' and len(chat['proposals'])==1
            assert call(base,'/api/state')['tasks']==[]
            call(base,'/api/approvals/'+chat['proposals'][0]['id'],{'approve':True})
            assert call(base,'/api/state')['tasks'][0]['title']=='Follow up on selected role'
            a=call(base,'/api/proposals',{'kind':'prepare_job','payload':{'job_id':j['id'],'notes':'Fixture application'}})
            call(base,'/api/approvals/'+a['id'],{'approve':True})
            assert call(base,'/api/state')['jobs'][0]['status']=='Approved'
            call(base,'/api/jobs/'+j['id']+'/submission',{'receipt':'Fixture submission confirmation'})
            assert call(base,'/api/state')['jobs'][0]['status']=='Applied'
            print('PASS: HTTP health → model handshake → job ingest/rank → inbox classification → agent proposal → approval → task persisted → job approval → receipt → Applied.')
        finally:
            proc.terminate();proc.wait(timeout=10);model.shutdown()
if __name__=='__main__':main()
