"""Supabase Auth + RLS PostgREST store. No service-role key is used."""
import os, contextvars, time, json, uuid
from urllib.parse import urlsplit
import httpx
from .store import default_state
from fastapi import HTTPException
session=contextvars.ContextVar('supabase_session',default=None)
class CloudStore:
    def __init__(self,url=None,key=None,client=None):
        self.url=(url or os.getenv('SUPABASE_URL','')).rstrip('/')
        self.key=key or os.getenv('SUPABASE_PUBLISHABLE_KEY','')
        parsed=urlsplit(self.url)
        if parsed.scheme!='https' or not parsed.hostname or not self.key or parsed.username or parsed.password:
            raise ValueError('SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY required. Use a publishable/anon key.')
        if self.key.startswith('sb_secret_'):raise ValueError('Do not use a Supabase secret key')
        # Legacy anon JWTs are accepted; explicitly reject a service-role JWT.
        if self.key.count('.')==2:
            import base64
            try:
                raw=self.key.split('.')[1];claims=json.loads(base64.urlsafe_b64decode(raw+'='*(-len(raw)%4)))
                if claims.get('role')!='anon':raise ValueError('Use a Supabase anon key, never service role')
            except (ValueError,KeyError,TypeError):raise ValueError('Invalid Supabase publishable/anon key')
        self.client=client or httpx.Client(timeout=20)
    def req(self,method,path,token=None,**kwargs):
        headers={'apikey':self.key,**({'Authorization':'Bearer '+token} if token else {}),**kwargs.pop('headers',{})}
        try:r=self.client.request(method,self.url+path,headers=headers,**kwargs)
        except httpx.HTTPError:raise HTTPException(503,'Supabase unavailable')
        return r
    def auth(self,kind,payload):
        r=self.req('POST','/auth/v1/token',params={'grant_type':kind},json=payload)
        if r.status_code>=400:raise HTTPException(401,'Supabase sign-in or session refresh failed')
        data=r.json()
        if not data.get('access_token') or not data.get('refresh_token'):raise HTTPException(401,'Invalid auth response')
        return data
    def verify(self,token):
        if not token:raise HTTPException(401,'Sign in required')
        r=self.req('GET','/auth/v1/user',token)
        if r.status_code!=200:raise HTTPException(401,'Session expired or invalid')
        try:return str(uuid.UUID(r.json()['id']))
        except Exception:raise HTTPException(401,'Invalid account identifier')
    def access(self):
        ctx=session.get()
        if not ctx:raise HTTPException(401,'Sign in required')
        return ctx
    def row(self):
        token,user=self.access();path='/rest/v1/manning_workspaces'
        r=self.req('GET',path,token,params={'user_id':'eq.'+user,'select':'data,revision'})
        if r.status_code!=200:raise HTTPException(503,'Workspace database unavailable; apply Supabase migration')
        rows=r.json()
        if rows:return rows[0]
        r=self.req('POST',path,token,json={'user_id':user,'data':default_state(),'revision':0},headers={'Prefer':'resolution=ignore-duplicates,return=minimal'})
        if r.status_code not in (200,201,204,409):raise HTTPException(503,'Could not initialize workspace')
        r=self.req('GET',path,token,params={'user_id':'eq.'+user,'select':'data,revision'})
        if r.status_code!=200 or not r.json():raise HTTPException(503,'Could not read workspace')
        return r.json()[0]
    def read(self):
        value=self.row()['data'];base=default_state();base.update(value);return base
    def mutate(self,fn):
        token,user=self.access()
        # Optimistic compare-and-set protects concurrent mobile and desktop writes.
        for _ in range(4):
            row=self.row();s=default_state();s.update(row['data']);result=fn(s)
            r=self.req('PATCH','/rest/v1/manning_workspaces',token,params={'user_id':'eq.'+user,'revision':'eq.'+str(row['revision'])},headers={'Prefer':'return=representation'},json={'data':s,'revision':row['revision']+1,'updated_at':__import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat()})
            if r.status_code!=200:raise HTTPException(503,'Unable to save workspace')
            if r.json():return result
        raise HTTPException(409,'Workspace changed on another device; refresh and retry')
    def upload(self,id,data):
        token,user=self.access()
        r=self.req('POST','/storage/v1/object/manning-documents/'+user+'/'+id,token,content=data,headers={'Content-Type':'application/octet-stream','x-upsert':'false'})
        if r.status_code not in (200,201):raise HTTPException(503,'Private document upload failed')
    def download(self,id):
        token,user=self.access()
        r=self.req('GET','/storage/v1/object/authenticated/manning-documents/'+user+'/'+id,token)
        if r.status_code!=200:raise HTTPException(404,'Private document unavailable')
        return r.content
