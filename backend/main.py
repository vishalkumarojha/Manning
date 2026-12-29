import asyncio, contextlib, os, re, json, pathlib, datetime as dt, hmac
from typing import Any
from urllib.parse import urlsplit
from fastapi import FastAPI, HTTPException, UploadFile, File, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from .store import Store,uid,now,log
from .domain import *
from .llm import Model
from .security import flagged,model_action,clean_text
from .cloud import CloudStore, session
from .workflows import inbox_proposals,job_candidates,auto_prepare,ics
from . import planner as adaptive
from . import discovery
ROOT=pathlib.Path(__file__).resolve().parents[1]
class ChatInput(BaseModel): message:str=Field(min_length=1,max_length=4000)
class ApprovalInput(BaseModel): approve:bool
class ImportInput(BaseModel):
    restore:str=''
    jobs:list[dict]=Field(default_factory=list);messages:list[dict]=Field(default_factory=list);events:list[dict]=Field(default_factory=list)
class SourceInput(BaseModel):
    provider:str;slug:str;company:str;enabled:bool=True
class ProposalInput(BaseModel): kind:str;payload:dict
class FeedbackInput(BaseModel): term:str=Field(min_length=1,max_length=80);positive:bool=True
class ProfileInput(BaseModel):
    name:str='';skills:str='';roles:str='';locations:str='';graduation:str='2027';stipend:int=Field(ge=0,default=35000);target:int=Field(ge=1,le=100,default=10)
def default_scanner(source):
    from local.sync import scan_board
    return scan_board(f"{source['provider']}:{source['slug']}:{source['company']}")
def create_app(db_path=None,model=None,scanner=None,background=True,cloud_store=None,mailer=None,calendar_writer=None):
    cloud=cloud_store is not None or (db_path is None and os.getenv('MANNING_MODE')=='supabase')
    db=(cloud_store or CloudStore()) if cloud else Store(db_path or os.getenv('MANNING_DB',str(ROOT/'data'/'manning.sqlite3')))
    files=None if cloud else pathlib.Path(db.path).parent/'documents'
    if files:files.mkdir(exist_ok=True)
    llm=model or Model();scan_board=scanner or default_scanner
    def do_scan():
        sources=[x for x in db.read()['sources'] if x.get('enabled')]
        results=[]
        for source in sources:
            try:
                items=scan_board(source)
                n=db.mutate(lambda s:import_snapshot(s,{'jobs':items}))
                results.append(dict(company=source['company'],ok=True,imported=n['jobs']))
            except Exception as e:results.append(dict(company=source['company'],ok=False,error=str(e)[:300]))
        def finish(s):s['last_scan']=dict(date=now(),results=results);log(s,'Public board scan finished');return s['last_scan']
        return db.mutate(finish)
    def do_google_sync():
        if cloud:
            from .cloud_google import configured,snapshot
            if db.access()[1]!=os.getenv('MANNING_CRON_USER_ID'):raise HTTPException(403,'Google connection belongs to the configured owner')
            if not configured():raise HTTPException(409,'Cloud Google OAuth not configured')
            try:
                payload=snapshot()
                def save(s):
                    result=import_snapshot(s,payload)
                    if s.get('planner_auto') and (not s.get('planner_plan') or s['planner_plan'].get('fingerprint')!=adaptive.fingerprint(s)):
                        result['planner']=adaptive.generate(s)['id']
                    return result
                return db.mutate(save)
            except Exception:raise HTTPException(502,'Cloud Google sync failed; verify OAuth and quotas')
        if not (ROOT/'local'/'token.json').exists():raise HTTPException(409,'Complete local Google OAuth first: python local/sync.py --google')
        try:
            from local.sync import google_sync as sync, QUERY
            from types import SimpleNamespace
            messages,events=sync(SimpleNamespace(query=QUERY,limit=50,noninteractive=True))
            def sync_state(s):
                result=import_snapshot(s,{'messages':messages,'events':events})
                if s.get('planner_auto') and (not s.get('planner_plan') or s['planner_plan'].get('fingerprint')!=adaptive.fingerprint(s)):
                    result['planner']=adaptive.generate(s)['id']
                return result
            return db.mutate(sync_state)
        except ImportError:raise HTTPException(503,'Install local/requirements.txt first')
        except Exception as e:raise HTTPException(502,'Google sync failed: '+type(e).__name__)
    def run_discovery():
        sync='disabled'
        if db.read().get('google_autosync'):
            try:do_google_sync();sync='completed'
            except Exception:sync='failed; check OAuth'
        scan=do_scan()
        return db.mutate(lambda s:discovery.build(s,scan,sync))
    def run_automation(scan=True):
        scan_result=do_scan() if scan else None
        s=db.read();drafts={};model_drafts=0
        for j,r in job_candidates(s,s.get('automation',{}).get('min_score',60)):
            # Limit optional LLM calls per cycle; fallback is explicitly a checklist.
            draft='Review eligibility and compensation. Matching signals: '+', '.join(r['reasons'])+'. Add a tailored resume and verify all application answers.'
            if s.get('automation',{}).get('llm_drafts') and model_drafts<3:
                try:
                    response=llm.ask('Draft a truthful application cover letter using only this profile and verified facts. Return reply only.',{'profile':s['profile'],'job':{k:j[k] for k in ('title','company','description','location')},'approved_memory':memory_context(s,j['title']+' '+j['description'])})
                    draft=text(response['reply'],8000);model_drafts+=1
                except Exception:pass
            drafts[j['id']]=draft
        def finish(st):
            actions=inbox_proposals(st);jobs=auto_prepare(st,drafts);st['last_automation']={'date':now(),'inbox_proposals':len(actions),'job_proposals':len(jobs),'model_drafts':model_drafts,'scan':scan_result};log(st,'Automation cycle prepared review queue');return st['last_automation']
        return db.mutate(finish)
    @contextlib.asynccontextmanager
    async def life(app):
        async def loop():
            while True:
                await asyncio.sleep(900)
                settings=db.read()
                if discovery.due(settings):
                    try:await asyncio.to_thread(run_discovery)
                    except Exception:db.mutate(lambda s:log(s,'Daily discovery failed; retry on next tick'))
                if settings.get('automation',{}).get('enabled'):await asyncio.to_thread(run_automation,True)
                elif settings.get('autoscan'):await asyncio.to_thread(do_scan)
                if settings.get('google_autosync'):
                    try:await asyncio.to_thread(do_google_sync)
                    except Exception as exc:
                        db.mutate(lambda s:log(s,'Background Google sync failed; check local OAuth configuration'))
        task=asyncio.create_task(loop()) if background and not cloud else None
        try:yield
        finally:
            if task:task.cancel();await asyncio.gather(task,return_exceptions=True)
    app=FastAPI(title='Personalized Manning API',version='0.4.1',lifespan=life);app.state.db=db
    @app.middleware('http')
    async def local_boundary(request:Request,call_next):
        host=request.url.hostname
        if not cloud and host not in (('127.0.0.1','localhost','::1','testserver') if db_path else ('127.0.0.1','localhost','::1')):return JSONResponse({'detail':'Local service only'},status_code=403)
        origin=request.headers.get('origin')
        if origin and urlsplit(origin).netloc != request.url.netloc:return JSONResponse({'detail':'Cross-origin access blocked'},status_code=403)
        handle=None
        if cloud and request.url.path.startswith('/api/') and request.url.path not in ('/api/health','/api/auth/login','/api/auth/refresh','/api/auth/logout','/api/cron/tick'):
            auth=request.headers.get('authorization','')
            token=auth[7:] if auth.startswith('Bearer ') else request.cookies.get('manning_access')
            try:user=await asyncio.to_thread(db.verify,token)
            except HTTPException as exc:return JSONResponse({'detail':exc.detail},status_code=exc.status_code)
            handle=session.set((token,user))
        try:response=await call_next(request)
        finally:
            if handle is not None:session.reset(handle)
        response.headers['X-Content-Type-Options']='nosniff';response.headers['Referrer-Policy']='no-referrer';response.headers['Cache-Control']='no-store'
        return response
    def auth_response(data):
        result=JSONResponse({'authenticated':True,'expires_in':data.get('expires_in',3600)})
        result.set_cookie('manning_access',data['access_token'],httponly=True,secure=True,samesite='strict',max_age=int(data.get('expires_in',3600)),path='/')
        result.set_cookie('manning_refresh',data['refresh_token'],httponly=True,secure=True,samesite='strict',path='/api/auth',max_age=30*86400)
        return result
    @app.post('/api/auth/login')
    def login(p:dict):
        if not cloud:raise HTTPException(400,'Local mode does not use cloud login')
        email=text(p.get('email'),320);password=p.get('password')
        if not email or not isinstance(password,str) or not password or len(password)>1024:raise HTTPException(400,'Email and password required')
        return auth_response(db.auth('password',{'email':email,'password':password}))
    @app.post('/api/auth/refresh')
    def refresh_auth(req:Request):
        if not cloud:raise HTTPException(400,'Local mode')
        refresh=req.cookies.get('manning_refresh')
        if not refresh:raise HTTPException(401,'Sign in required')
        return auth_response(db.auth('refresh_token',{'refresh_token':refresh}))
    @app.post('/api/auth/logout')
    def logout(req:Request):
        if cloud and req.cookies.get('manning_access'):
            try:db.req('POST','/auth/v1/logout',req.cookies['manning_access'])
            except HTTPException:pass
        r=JSONResponse({'authenticated':False});r.delete_cookie('manning_access',path='/');r.delete_cookie('manning_refresh',path='/api/auth');return r
    @app.exception_handler(DomainError)
    async def domain_error(req,exc):return JSONResponse(status_code=400,content={'detail':str(exc)})
    @app.get('/api/health')
    def health():return {'status':'ok','database':'supabase' if cloud else 'sqlite','version':'0.4.1','mode':'cloud' if cloud else 'local'}
    @app.post('/api/cron/tick')
    def cron_tick(req:Request):
        # Single-user cloud scheduled job; no broad database service-role credential.
        secret=os.getenv('MANNING_CRON_SECRET','')
        supplied=req.headers.get('authorization','')
        if not cloud or len(secret)<32 or not hmac.compare_digest(supplied,'Bearer '+secret):raise HTTPException(403,'Cloud scheduler not authorized')
        owner=os.getenv('MANNING_CRON_USER_ID','')
        email=os.getenv('MANNING_CRON_USER_EMAIL','')
        password=os.getenv('MANNING_CRON_USER_PASSWORD','')
        if not all((owner,email,password)):raise HTTPException(503,'Cloud scheduler account not configured')
        auth=db.auth('password',{'email':email,'password':password});token=auth['access_token']
        user=db.verify(token)
        if user!=owner:raise HTTPException(403,'Cloud scheduler account mismatch')
        handle=session.set((token,user))
        try:
            s=db.read();result={}
            if discovery.due(s):result['discovery']=run_discovery()
            if s.get('google_autosync'):result['google']=do_google_sync()
            if s.get('automation',{}).get('enabled') or s.get('autoscan'):result['scan']=do_scan()
            if s.get('automation',{}).get('enabled'):
                # Scheduled work is deterministic; never burns AI quota or sends mail.
                def prepare(st):
                    actions=inbox_proposals(st);jobs=auto_prepare(st,{j['id']:'Verify eligibility, compensation and tailored documents. '+', '.join(r['reasons']) for j,r in job_candidates(st,st.get('automation',{}).get('min_score',60))})
                    return {'inbox_proposals':len(actions),'job_proposals':len(jobs)}
                result['automation']=db.mutate(prepare)
            def replan(st):
                if st.get('planner_auto') and (not st.get('planner_plan') or st['planner_plan'].get('fingerprint')!=adaptive.fingerprint(st)):
                    return adaptive.generate(st)['id']
            result['planner']=db.mutate(replan)
            return {'ok':True,'result':result}
        finally:session.reset(handle)
    @app.get('/api/security')
    def security():
        s=db.read()
        return {'quarantined_messages':sum(flagged(m,('subject','body','from')) for m in s['messages']),'quarantined_jobs':sum(flagged(j,('title','description','company')) for j in s['jobs']),'approval_required':True,'model_external_actions':False}
    @app.get('/api/model')
    def model_status():return llm.status()
    @app.get('/api/state')
    def state():return db.read()
    @app.put('/api/profile')
    def profile(p:ProfileInput):
        def run(s):s['profile'].update(p.model_dump());log(s,'Profile updated');return s['profile']
        return db.mutate(run)
    @app.post('/api/import')
    def ingest(p:ImportInput):
        if p.restore:
            import hashlib, base64, concurrent.futures, contextvars
            from .store import default_state
            digest=lambda b:hashlib.sha256(b).hexdigest()
            allowed=["6a193e5f62176365975fbc83ce53d4d8bece2645edc2d4dd79f71dffd284a0d7", "123d4db3c9ca4ee84c51c1432f3328eac86b5824c9c983122f83165a4cc4e76a", "471bdceca8477841ffa8b3a2544e051103da55b2835ee1391ff2b70b22b78c11", "d9a5b2a3cf212e950e74c439b58845f36f7803533da21135af95db7f2824d25b", "90a0046f203a408a97eac31a7cf2d30ef8fa1285191cab4d33b17fc1332a099a", "c05f8038f0e825ec668ad9a71a1b6f4d68c31f2932f46d0b3ce51458502f8b98", "9fa1170c394386dbbc79bccff86a0e81cb66c0461c219fb5562f8a1ed484e585", "2f21b5e621cdbe06344d5b5df56febfb7c365a5d599f96bcf6b2747da3b0c8cb", "fe9796935b8ba68ece43219ef0ee9b9e8aa0bedf88eeb9177f8b480f16e80985", "7004104375f50f6a489fdf985f0304a0b4da3c4c53b3a2856cad8472ea6ca187", "c7ff61ece24ec23b95d6c0f05e97ffbffd9e2578dcd033107833545d060b5c26", "218c3d930eba1ae95fd416e1be93a3f554d8522ed6f60bcb5b27e8037c889e96"]
            if not cloud or digest(db.access()[1].encode())!='efaa3fc85a3d1c7c201098f367a86a542c0eaa8ff72c3607345deac05815c6e9' or digest(p.restore.encode()) not in allowed:
                raise HTTPException(403,'Unrecognized restore batch')
            batch=allowed.index(digest(p.restore.encode()))
            payload=json.loads(base64.b64decode(p.restore) if batch==0 else p.restore)
            if batch==0:
                def merge(s):
                    data=payload['state']
                    for k in ('jobs','tasks','events','memories'):
                        if s.get(k) and s[k]!=data[k]:raise HTTPException(409,'Workspace contains other records')
                    if s.get('profile') not in (default_state()['profile'],data['profile'],{}):raise HTTPException(409,'Existing profile')
                    if s.get('docs'):raise HTTPException(409,'Existing documents')
                    for k in ('jobs','tasks','events','memories','profile'):s[k]=data[k]
                    s['_pendingDocuments']=data['docs']
                    log(s,'Restored jobs, tasks, calendar, profile and memories')
                    return {'jobs':len(s['jobs'])}
                return db.mutate(merge)
            s=db.read()
            if 'verify' in payload:
                if s.get('_pendingDocuments') or len(s['docs'])!=242 or any(len(s[k])!=n for k,n in [('jobs',71),('events',111),('tasks',10),('memories',46)]):
                    raise HTTPException(409,'Incomplete restore')
                return {'verified':True}
            pending={d['id']:d for d in s.get('_pendingDocuments',[])}
            saved={d['id'] for d in s['docs']}
            def put(pair):
                key,encoded=pair
                if key in saved:return
                data=base64.b64decode(encoded,validate=True)
                if key not in pending or digest(data)!=pending[key]['sha256']:raise HTTPException(409,'Document mismatch')
                try:db.upload(key,data)
                except HTTPException:pass
                if db.download(key)!=data:raise HTTPException(409,'Document verification failed')
            with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
                futures=[pool.submit(contextvars.copy_context().run,put,item) for item in payload['files'].items()]
                for f in futures:f.result()
            def finish(st):
                remaining=[]
                for d in st.get('_pendingDocuments',[]):
                    if d['id'] in payload['files']:st['docs'].append(d)
                    else:remaining.append(d)
                if remaining:st['_pendingDocuments']=remaining
                else:st.pop('_pendingDocuments',None)
                log(st,'Verified documents: '+str(len(st['docs'])))
                return {'documents':len(st['docs'])}
            return db.mutate(finish)
        def run(s):
            result=import_snapshot(s,p.model_dump())
            if s.get('automation',{}).get('enabled'):result['proposals']=len(inbox_proposals(s))
            if s.get('planner_auto') and (not s.get('planner_plan') or s['planner_plan'].get('fingerprint')!=adaptive.fingerprint(s)):result['planner']=adaptive.generate(s)['id']
            return result
        return db.mutate(run)
    @app.post('/api/jobs')
    def job(p:dict):return db.mutate(lambda s:dict(zip(('job','created'),add_job(s,p))))
    @app.post('/api/jobs/{id}/draft')
    def draft(id:str):
        s=db.read();j=find(s,'jobs',id)
        if flagged(j,('title','description','company')):raise HTTPException(409,'Job quarantined for security review')
        try:
            result=llm.ask('Draft concise, truthful application answers and a cover-letter draft for the selected job. Do not invent qualifications or submit anything. Return reply only, no actions.',{'job':{k:j[k] for k in ('title','company','location','description','source')},'profile':s['profile'],'approved_memory':memory_context(s,j['title']+' '+j['description'])})
            return {'draft':text(result['reply'],8000),'mode':'LLM','needs_review':True}
        except Exception:
            raise HTTPException(503,'Configured LLM unavailable. Start the local model and retry, or enter answers manually.')
    @app.get('/api/discovery')
    def discovery_status():
        s=db.read();return {'enabled':s.get('discovery_enabled',False),'latest':s.get('daily_discovery')}
    @app.post('/api/discovery/settings')
    def discovery_settings(p:dict):
        def save(s):
            s['discovery_enabled']=p.get('enabled') is True
            return {'enabled':s['discovery_enabled']}
        return db.mutate(save)
    @app.post('/api/discovery/run')
    def discovery_run():return run_discovery()
    @app.get('/api/recommendations')
    def recommendations():return ranked_jobs(db.read())
    def ranked_jobs(s):
        ranked=[dict(job=j,**score(j,s['profile'],s.get('feedback',{}))) for j in s['jobs'] if j['status']=='Discovered' and not flagged(j,('title','description','company'))]
        return sorted(ranked,key=lambda j:j['score'],reverse=True)
    @app.post('/api/preferences/feedback')
    def feedback(p:FeedbackInput):
        def run(s):
            f=s.setdefault('feedback',{});term=text(p.term,80);f[term]=max(-25,min(25,f.get(term,0)+(5 if p.positive else -5)));log(s,'Recommendation preference updated: '+term);return f
        return db.mutate(run)
    @app.get('/api/inbox/actions')
    def inbox():return smart_actions(db.read())
    @app.post('/api/inbox/{id}/review')
    def review(id:str):
        def run(s):m=find(s,'messages',id);m['reviewed']=True;return m
        return db.mutate(run)
    @app.post('/api/proposals')
    def proposal(p:ProposalInput):return db.mutate(lambda s:propose(s,p.kind,p.payload))
    @app.post('/api/approvals/{id}')
    def approval(id:str,p:ApprovalInput):return db.mutate(lambda s:decide(s,id,p.approve))
    @app.post('/api/jobs/{id}/submission')
    def submission(id:str,p:dict):return db.mutate(lambda s:confirm_submission(s,id,p.get('receipt')))
    @app.post('/api/jobs/{id}/status')
    def job_status(id:str,p:dict):
        def run(s):
            j=find(s,'jobs',id);target=p.get('status')
            allowed={'Discovered':['Skipped'],'Skipped':['Discovered'],'Applied':['Interview','Rejected','Offer'],'Interview':['Rejected','Offer']}
            if target not in allowed.get(j['status'],[]):raise DomainError('Invalid status transition')
            j['status']=target;log(s,f"{j['company']} — {target}");return j
        return db.mutate(run)
    @app.post('/api/tasks/{id}/toggle')
    def toggle(id:str):
        def run(s):t=find(s,'tasks',id);t['done']=not t['done'];log(s,'Task updated');return t
        return db.mutate(run)
    @app.post('/api/sources')
    def source(p:SourceInput):
        if p.provider not in ('greenhouse','lever') or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',p.slug) or not text(p.company):raise DomainError('Invalid public board')
        def run(s):
            if any(x['provider']==p.provider and x['slug']==p.slug for x in s['sources']):raise DomainError('Board already configured')
            x=dict(id=uid(),**p.model_dump());s['sources'].append(x);log(s,'Added public board '+p.company);return x
        return db.mutate(run)
    @app.post('/api/scan')
    def scan():return do_scan()
    @app.put('/api/autoscan')
    def autoscan(p:dict):
        if cloud:raise HTTPException(409,'Continuous scanning requires the local runner; manual scans work in cloud mode')
        def run(s):s['autoscan']=p.get('enabled') is True;return {'enabled':s['autoscan'],'interval_minutes':15}
        return db.mutate(run)
    @app.get('/api/today')
    def today():return today_summary(db.read())
    def today_summary(s):
        day=dt.datetime.now(dt.timezone.utc).date().isoformat()
        tasks=sorted([t for t in s['tasks'] if not t['done']],key=lambda t:(t.get('due') or '9999',t.get('priority')!='high'))
        events=sorted([e for e in s['events'] if e['start'][:10]>=day and e.get('status')!='cancelled'],key=lambda e:e['start'])
        return {'tasks':tasks[:30],'events':events[:20],'overdue':sum(bool(t.get('due')) and t['due'][:10]<day for t in tasks),'pending':sum(a['status']=='Pending' for a in s['approvals']),'jobs':len(s['jobs']),'inbox':len(smart_actions(s))}
    @app.get('/api/planner')
    def planner_state():return planner_summary(db.read())
    def planner_summary(s):
        p=s.get('planner_plan');return {'plan':p,'stale':bool(p and p['fingerprint']!=adaptive.fingerprint(s) and p['status']=='Draft'),'auto':bool(s.get('planner_auto'))}
    @app.post('/api/planner/generate')
    def planner_generate(p:dict):
        return db.mutate(lambda s:adaptive.generate(s,start=p.get('start'),days=p.get('days',7),work_start=p.get('workStart',9),work_end=p.get('workEnd',21)))
    @app.put('/api/planner/auto')
    def planner_auto(p:dict):
        def run(s):s['planner_auto']=p.get('enabled') is True;return {'enabled':s['planner_auto']}
        return db.mutate(run)
    @app.post('/api/planner/override')
    def planner_override(p:dict):
        return db.mutate(lambda s:adaptive.override(s,p))
    @app.post('/api/planner/{id}/approve')
    def planner_approve(id:str,p:dict):
        return db.mutate(lambda s:adaptive.approve(s,id,p.get('sourceIds')))
    @app.post('/api/planner/{id}/decline')
    def planner_decline(id:str):
        return db.mutate(lambda s:adaptive.dismiss(s,id))
    @app.get('/api/planner/{id}/ics')
    def planner_ics(id:str):
        s=db.read();events=[e for e in s['events'] if e.get('plannerPlanId')==id and e.get('approvalStatus')=='Approved' and e.get('status')!='cancelled']
        if not events:raise HTTPException(404,'Approve the selected schedule first')
        lines=['BEGIN:VCALENDAR','VERSION:2.0','PRODID:-//Manning//Adaptive planner//EN','CALSCALE:GREGORIAN']
        for e in events:
            # Reuse safe escaped event rendering; each approved block has stable UID.
            lines.append('BEGIN:VEVENT')
            lines.extend(ics(e).split('BEGIN:VEVENT\r\n',1)[1].split('END:VEVENT',1)[0].splitlines())
            lines.extend(['BEGIN:VALARM','TRIGGER:-PT15M','ACTION:DISPLAY','DESCRIPTION:Manning reminder','END:VALARM','END:VEVENT'])
        return Response('\r\n'.join(lines+['END:VCALENDAR','']),media_type='text/calendar',headers={'Content-Disposition':'attachment; filename="manning-approved-plan.ics"'})
    @app.post('/api/automation/run')
    def automate(p:dict):
        return run_automation(p.get('scan',True) is True)
    @app.put('/api/automation/config')
    def automation_config(p:dict):
        if not isinstance(p.get('min_score',60),int) or not 0<=p.get('min_score',60)<=100:raise DomainError('Match threshold must be 0–100')
        def run(s):
            s['automation']={'enabled':p.get('enabled') is True,'min_score':p.get('min_score',60),'llm_drafts':p.get('llm_drafts') is True};log(s,'Automation configuration updated');return s['automation']
        return db.mutate(run)
    @app.get('/api/events/{id}/ics')
    def event_ics(id:str):
        e=find(db.read(),'events',id);return Response(ics(e),media_type='text/calendar',headers={'Content-Disposition':'attachment; filename="manning-event.ics"'})
    @app.post('/api/events/{id}/publish')
    def calendar_publish(id:str):
        if cloud:
            def queue(s):
                e=find(s,'events',id)
                if e.get('source')=='Google Calendar' or e.get('publishStatus'):raise DomainError('Event already published or queued')
                if not e.get('end'):raise DomainError('End time required to publish')
                for k in ('start','end'):
                    if dt.datetime.fromisoformat(e[k].replace('Z','+00:00')).tzinfo is None:raise DomainError('Timezone-aware times required')
                e['publishStatus']='Queued';log(s,'Calendar event queued for authorized local worker');return e
            return db.mutate(queue)
        if not calendar_writer and not (ROOT/'local'/'calendar_token.json').exists():raise HTTPException(409,'Authorize calendar writes: python local/google_write.py calendar')
        def reserve(s):
            e=find(s,'events',id)
            if e.get('source')=='Google Calendar' or e.get('publishStatus'):raise DomainError('Event already published or needs reconciliation')
            if not e.get('end'):raise DomainError('End time required to publish')
            for k in ('start','end'):
                if dt.datetime.fromisoformat(e[k].replace('Z','+00:00')).tzinfo is None:raise DomainError('Publish requires timezone-aware times')
            e['publishStatus']='Sending';return e
        event=db.mutate(reserve)
        try:
            from local.google_write import publish_event
            result=(calendar_writer or publish_event)(event)
            if not result.get('id'):raise RuntimeError('No provider ID')
        except Exception:
            db.mutate(lambda s:find(s,'events',id).update(publishStatus='Unknown'))
            raise HTTPException(502,'Calendar publication uncertain. Verify Google Calendar before retrying.')
        def complete(s):
            item=find(s,'events',id);item.update(publishStatus='Published',googleEventId=result['id']);log(s,'Calendar event published');return item
        return db.mutate(complete)
    @app.post('/api/approvals/{id}/send-email')
    def send_email(id:str):
        if cloud:
            def queue(s):
                a=find(s,'approvals',id)
                if a['kind']!='send_application_email' or a['status']!='Approved' or a.get('executionStatus'):raise DomainError('Approved, unsent application email required')
                j=find(s,'jobs',a['payload']['job_id'])
                if j['status']!='Approved' or j.get('sendStatus'):raise DomainError('Job not approved or already queued')
                a['executionStatus']='Queued';j['sendStatus']='Queued';log(s,'Approved email queued for local worker');return j
            return db.mutate(queue)
        if not mailer and not (ROOT/'local'/'mail_token.json').exists():raise HTTPException(409,'Authorize Gmail send: python local/google_write.py mail')
        def reserve(s):
            a=find(s,'approvals',id)
            if a['kind']!='send_application_email' or a['status']!='Approved' or a.get('executionStatus'):raise DomainError('Approved, unsent application email required')
            j=find(s,'jobs',a['payload']['job_id'])
            if j['status']!='Approved' or j.get('sendStatus'):raise DomainError('Job not approved or already sending')
            attachments=[]
            for d in a['payload']['documentIds']:
                doc=find(s,'docs',d);attachments.append((doc['name'],(files/d).read_bytes()))
            j['sendStatus']='Sending';a['executionStatus']='Sending';return a['payload'],attachments
        payload,attachments=db.mutate(reserve)
        try:
            from local.google_write import send_application
            result=(mailer or send_application)(payload,attachments)
            if not result.get('id'):raise RuntimeError('No provider ID')
        except Exception:
            def unknown(s):find(s,'approvals',id).update(executionStatus='Unknown');find(s,'jobs',payload['job_id']).update(sendStatus='Unknown')
            db.mutate(unknown);raise HTTPException(502,'Email submission uncertain. Verify Gmail sent mail; do not resend automatically.')
        def complete(s):
            a=find(s,'approvals',id);a.update(executionStatus='Sent',providerMessageId=result['id']);j=confirm_submission(s,payload['job_id'],'Gmail sent message ID: '+result['id']);j['sendStatus']='Sent';return j
        return db.mutate(complete)
    @app.post('/api/worker/claim')
    def worker_claim(p:dict):
        if not cloud:raise HTTPException(400,'Worker claim is for authenticated cloud workspaces')
        def run(s):
            for a in s['approvals']:
                if p.get('mail') is True and a['kind']=='send_application_email' and a.get('executionStatus')=='Queued':
                    j=find(s,'jobs',a['payload']['job_id'])
                    if j['status']!='Approved' or j.get('sendStatus')!='Queued':continue
                    a['executionStatus']='Sending';j['sendStatus']='Sending';claim=uid();a['claim']=claim
                    return {'kind':'mail','id':a['id'],'claim':claim,'payload':a['payload'],'docs':[find(s,'docs',d) for d in a['payload']['documentIds']]}
            for e in s['events']:
                if p.get('calendar') is True and e.get('publishStatus')=='Queued':
                    e['publishStatus']='Sending';claim=uid();e['claim']=claim
                    return {'kind':'calendar','id':e['id'],'claim':claim,'payload':{k:v for k,v in e.items() if k!='claim'}}
            return {'kind':None}
        return db.mutate(run)
    @app.post('/api/worker/result')
    def worker_result(p:dict):
        if not cloud:raise HTTPException(400,'Worker result requires cloud mode')
        kind=p.get('kind');ok=p.get('ok') is True;receipt=text(p.get('provider_id'),500)
        if kind not in ('mail','calendar') or ok and not receipt:raise DomainError('Valid provider result required')
        def run(s):
            a=find(s,'approvals' if kind=='mail' else 'events',p.get('id'))
            statuskey='executionStatus' if kind=='mail' else 'publishStatus'
            if a.get('claim')!=p.get('claim') or a.get(statuskey)!='Sending':raise DomainError('Invalid or already completed worker claim')
            a[statuskey]=('Sent' if kind=='mail' else 'Published') if ok else 'Unknown'
            if kind=='mail':
                j=find(s,'jobs',a['payload']['job_id']);j['sendStatus']=a[statuskey]
                if ok:a['providerMessageId']=receipt;confirm_submission(s,j['id'],'Gmail sent message ID: '+receipt)
            elif ok:a['googleEventId']=receipt
            log(s,'Worker reported '+a[statuskey]);return {'status':a[statuskey]}
        return db.mutate(run)
    @app.get('/api/integrations')
    def integrations():
        from .cloud_google import configured
        hosted=cloud and db.access()[1]==os.getenv('MANNING_CRON_USER_ID') and configured()
        return {'google':{'credentials_present':not cloud and (ROOT/'local'/'credentials.json').exists(),'token_present':bool(hosted or (not cloud and (ROOT/'local'/'token.json').exists())),'scope':'read-only Gmail snippets and primary calendar','requires_local_oauth':not cloud,'hosted_read_only':bool(hosted),'mail_send_authorized':not cloud and (ROOT/'local'/'mail_token.json').exists(),'calendar_write_authorized':not cloud and (ROOT/'local'/'calendar_token.json').exists()},'phone':{'mode':'selected JSON or text import','native_companion':False},'job_portals':{'mode':'public board scan or approved alert import','authenticated_scraping':False}}
    @app.get('/api/workspace')
    def workspace():
        # One authenticated snapshot rather than six concurrent database reads.
        s=db.read()
        return {'state':s,'recommendations':ranked_jobs(s),'inbox':smart_actions(s),
                'integrations':integrations(),'today':today_summary(s),'planner':planner_summary(s)}
    @app.post('/api/integrations/google/sync')
    def google_sync():return do_google_sync()
    @app.put('/api/integrations/google/autosync')
    def google_autosync(p:dict):
        if cloud:
            from .cloud_google import configured
            if db.access()[1]!=os.getenv('MANNING_CRON_USER_ID'):raise HTTPException(403,'Google connection belongs to the configured owner')
            if not configured():raise HTTPException(409,'Configure cloud Google OAuth first')
        if not cloud and p.get('enabled') is True and not (ROOT/'local'/'token.json').exists():raise HTTPException(409,'Complete local Google OAuth first')
        def run(s):s['google_autosync']=p.get('enabled') is True;log(s,'Google background sync '+('enabled' if s['google_autosync'] else 'disabled'));return {'enabled':s['google_autosync'],'interval_minutes':15}
        return db.mutate(run)
    @app.post('/api/documents')
    async def document_upload(file:UploadFile=File(...)):
        name=pathlib.Path(file.filename or '').name
        if pathlib.Path(name).suffix.lower() not in ('.pdf','.docx','.txt'):raise DomainError('Only PDF, DOCX, TXT files allowed')
        data=await file.read(20*1024*1024+1)
        if len(data)>20*1024*1024:raise DomainError('File exceeds 20 MB')
        if name.lower().endswith('.pdf') and not data.startswith(b'%PDF-'):raise DomainError('Invalid PDF')
        if name.lower().endswith('.docx') and not data.startswith(b'PK'):raise DomainError('Invalid DOCX')
        id=uid()
        if cloud:await asyncio.to_thread(db.upload,id,data)
        else:
            path=files/id;path.write_bytes(data);path.chmod(0o600)
        def run(s):
            d=dict(id=id,name=name,size=len(data),date=now());s['docs'].append(d);log(s,'Vault document added');return d
        return db.mutate(run)
    @app.get('/api/documents/{id}')
    def download(id:str):
        doc=find(db.read(),'docs',id)
        if cloud:
            from urllib.parse import quote
            return Response(db.download(doc['id']),media_type='application/octet-stream',headers={'Content-Disposition':"attachment; filename*=UTF-8''"+quote(doc['name'])})
        return FileResponse(files/doc['id'],filename=doc['name'],media_type='application/octet-stream')
    def resume_source(doc_id):
        doc=find(db.read(),'docs',doc_id)
        if not doc['name'].lower().endswith('.pdf'):raise DomainError('Select an original PDF résumé')
        return db.download(doc_id) if cloud else (files/doc_id).read_bytes()
    @app.get('/api/jobs/{job_id}/resume/{doc_id}')
    def resume_inspect(job_id:str,doc_id:str):
        from .resume import inspect_template,ResumeError
        job=find(db.read(),'jobs',job_id)
        try:return inspect_template(resume_source(doc_id),job['description'])
        except ResumeError as exc:raise DomainError(str(exc))
    @app.post('/api/jobs/{job_id}/resume/{doc_id}/preview')
    def resume_preview(job_id:str,doc_id:str,p:dict):
        from .resume import render,ResumeError
        find(db.read(),'jobs',job_id)
        try:output=render(resume_source(doc_id),p.get('edits'),p.get('sourceSha256'))
        except ResumeError as exc:raise DomainError(str(exc))
        return Response(output,media_type='application/pdf',headers={'Content-Disposition':'inline; filename="resume-preview.pdf"'})
    @app.post('/api/jobs/{job_id}/resume/{doc_id}/save')
    def resume_save(job_id:str,doc_id:str,p:dict):
        from .resume import render,ResumeError
        if p.get('approved') is not True:raise DomainError('Review the preview and explicitly approve the document')
        job=find(db.read(),'jobs',job_id)
        try:output=render(resume_source(doc_id),p.get('edits'),p.get('sourceSha256'))
        except ResumeError as exc:raise DomainError(str(exc))
        id=uid()
        name=re.sub(r'[^A-Za-z0-9 _.-]','',job['company']+' - '+job['title'])[:120]+' - Resume.pdf'
        if cloud:db.upload(id,output)
        else:
            path=files/id;path.write_bytes(output);path.chmod(0o600)
        def save(s):
            j=find(s,'jobs',job_id)
            d=dict(id=id,name=name,size=len(output),date=now(),sourceDocumentId=doc_id,jobId=job_id,kind='tailored-resume')
            s['docs'].append(d);j.setdefault('resumeDraftIds',[]).append(id)
            log(s,'Approved tailored résumé saved; application submission requires separate approval')
            return d
        return db.mutate(save)
    @app.post('/api/chat')
    def chat(p:ChatInput):
        s=db.read();ranked=sorted([dict(id=j['id'],title=j['title'],company=j['company'],location=j['location'],status=j['status'],**score(j,s['profile'],s.get('feedback',{}))) for j in s['jobs'] if not flagged(j,('title','description','company'))],key=lambda j:j['score'],reverse=True)[:12]
        # Bounded context; never reveal credentials, file contents, or whole inbox to a model.
        context={'profile':s['profile'],'memory':memory_context(s,p.message),'conversation':s['chats'][-6:],'jobs':ranked,'application_history':[{k:j.get(k) for k in ('id','title','company','status','trackerStatus','deadline','appliedAt','nextAction','resumeName')} for j in relevant_records(s['jobs'],p.message,('title','company','status','notes'),18)],'job_descriptions':[{'id':j['id'],'description':j['description'][:2200]} for j in s['jobs'] if j['id'] in {r['id'] for r in ranked[:5]}],'messages':[{k:m.get(k) for k in ('id','subject','category','date')} for m in s['messages'][-15:] if not flagged(m,('subject','body','from'))],'tasks':relevant_records(sorted(s['tasks'],key=lambda t:(t.get('done',False),t.get('due') or '9999')),p.message,('title','notes'),15),'events':relevant_records(sorted(s['events'],key=lambda e:(e['start'][:10]<dt.datetime.now(dt.timezone.utc).date().isoformat(),e['start'])),p.message,('title','type'),12),'documents':relevant_records(s['docs'],p.message,('name',),15),'today':now()}
        mode='local rules';actions=[]
        try:
            answer=llm.ask(p.message,context);reply=text(answer['reply'],8000);actions=answer.get('actions',[])[:4];mode='LLM'
        except Exception:
            q=p.message.lower()
            if 'task' in q and re.match(r'^(?:add|create|remind me)',q):
                title=re.sub(r'^(?:add|create)\s+(?:a\s+)?task\s*[:\-]?\s*|^remind me to\s+','',p.message,flags=re.I).strip()
                if title and title!=p.message:actions=[dict(kind='create_task',payload=dict(title=title))]
                reply='I can propose this task for your approval. The configured model is unavailable, so I am using basic local rules.'
            elif 'remember' in q and q.startswith('remember '):
                actions=[dict(kind='remember',payload=dict(value=p.message[9:].strip()))];reply='Review this memory before I save it. The model is offline.'
            elif any(w in q for w in ('application history','applied','submitted','application status')):
                jobs=relevant_records(s['jobs'],q,('title','company','status'),12);reply='Application history (imported status, not inferred):\n'+'\n'.join(f"• {j['company']} — {j['title']}: {j['status']}" for j in jobs)
            elif any(w in q for w in ('memory','memories','preference','profile','about me','background')):
                reply='Your saved personal context:\n'+'\n'.join('• '+m for m in memory_context(s,q,8))
            elif any(w in q for w in ('task','to-do','todo','deadline')):
                tasks=sorted([t for t in s['tasks'] if not t['done']],key=lambda t:t.get('due') or '9999');reply='Open tasks:\n'+'\n'.join('• '+t['title']+(' — '+t['due'] if t.get('due') else '') for t in tasks[:12])
            elif any(w in q for w in ('job','recommend','opening','apply')):
                available=[j for j in ranked if j['status']=='Discovered' and not flagged(j,('title','description','company'))][:5];reply=('Top locally ranked jobs:\n'+'\n'.join(f"• {j['title']} — {j['company']} ({j['score']}% heuristic match)" for j in available)) if available else 'No discovered jobs yet. Add a public career board or import job alerts.'
            elif any(w in q for w in ('inbox','email','interview','assessment')):
                a=smart_actions(s);reply=('Items to review:\n'+'\n'.join('• '+x['title'] for x in a[:8])) if a else 'No job-related inbox actions available. Sync or import messages first.'
            elif 'calendar' in q or 'schedule' in q:reply='Calendar: '+('; '.join(e['title']+' — '+e['start'] for e in sorted([e for e in s['events'] if e['start'][:10]>=dt.datetime.now(dt.timezone.utc).date().isoformat()],key=lambda e:e['start'])[:8]) or 'No imported events.')
            else:reply=f"Local summary: {len(s['jobs'])} jobs, {sum(not t['done'] for t in s['tasks'])} open tasks, {len(s['events'])} calendar events, {len(smart_actions(s))} inbox actions. My configured model is offline. Configure an approved cloud or local model for free-form conversation."
        def run(st):
            proposals=[]
            for a in actions:
                try:
                    safe=model_action(a,p.message)
                    if safe:proposals.append(propose(st,safe['kind'],safe['payload']))
                    else:log(st,'Blocked unsafe model action')
                except DomainError:continue
            st['chats'].extend([dict(role='user',content=p.message,date=now()),dict(role='assistant',content=reply,mode=mode,proposalIds=[a['id'] for a in proposals],date=now())]);st['chats']=st['chats'][-100:]
            return dict(reply=reply,mode=mode,proposals=proposals)
        return db.mutate(run)
    if (ROOT/'public').is_dir():app.mount('/',StaticFiles(directory=ROOT/'public',html=True),name='web')
    return app
app=create_app() if not os.getenv('VERCEL') else None
