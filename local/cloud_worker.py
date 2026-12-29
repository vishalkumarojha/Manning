"""Optional desktop bridge: authenticated cloud workspace ↔ user-authorized local connectors."""
import argparse,getpass,os,time,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import httpx
from backend.cloud import CloudStore
from local.sync import scan_board,google_sync,QUERY
from types import SimpleNamespace
from local.google_write import send_application,publish_event
from backend.llm import Model
ROOT=Path(__file__).resolve().parent
def main():
    p=argparse.ArgumentParser();p.add_argument('--app',required=True,help='HTTPS Manning deployment origin');p.add_argument('--once',action='store_true');p.add_argument('--google',action='store_true');p.add_argument('--send',action='store_true',help='Execute only explicitly approved and queued employer emails');p.add_argument('--calendar-write',action='store_true',help='Publish only explicitly queued calendar events');p.add_argument('--interval',type=int,default=900);args=p.parse_args()
    if not args.app.startswith('https://'):p.error('Cloud app must use HTTPS')
    cloud=CloudStore();auth=cloud.auth('password',{'email':input('Manning email: '),'password':getpass.getpass('Password: ')})
    client=httpx.Client(base_url=args.app.rstrip('/'),timeout=90);last_scan=0
    def call(method,path,data=None):
        nonlocal auth
        def req():return client.request(method,'/api'+path,headers={'Authorization':'Bearer '+auth['access_token']},**({'json':data} if data is not None else {}))
        r=req()
        if r.status_code==401:auth=cloud.auth('refresh_token',{'refresh_token':auth['refresh_token']});r=req()
        r.raise_for_status();return r
    while True:
        try:
            st=call('GET','/state').json()
            # A worker refreshes source data only at the chosen interval and only when enabled.
            if time.monotonic()-last_scan>=max(60,args.interval) or last_scan==0:
                last_scan=time.monotonic()
                if st.get('automation',{}).get('enabled') or st.get('autoscan'):
                    for src in st['sources']:
                        if not src.get('enabled'):continue
                        try:jobs=scan_board(f"{src['provider']}:{src['slug']}:{src['company']}");call('POST','/import',{'jobs':jobs})
                        except Exception as e:print('Board scan failed:',src['company'],type(e).__name__)
                if args.google:
                    m,e=google_sync(SimpleNamespace(query=QUERY,limit=50,noninteractive=True));call('POST','/import',{'messages':m,'events':e})
                if st.get('automation',{}).get('enabled'):call('POST','/automation/run',{'scan':False})
                print('Sync cycle complete.')
            for _ in range(10):
                claim=call('POST','/worker/claim',{'mail':args.send and (ROOT/'mail_token.json').exists(),'calendar':args.calendar_write and (ROOT/'calendar_token.json').exists()}).json()
                if not claim.get('kind'):break
                result={'kind':claim['kind'],'id':claim['id'],'claim':claim['claim'],'ok':False}
                try:
                    if claim['kind']=='mail':
                        docs=[(d['name'],call('GET','/documents/'+d['id']).content) for d in claim['docs']]
                        response=send_application(claim['payload'],docs)
                    else:response=publish_event(claim['payload'])
                    if response.get('id'):result.update(ok=True,provider_id=response['id'])
                except Exception:pass
                # Failure is uncertain, never retried automatically.
                call('POST','/worker/result',result)
                print('Processed explicitly queued '+claim['kind']+'; provider confirmation: '+str(result['ok']))
        except Exception as e:print('Worker cycle failed:',type(e).__name__)
        if args.once:break
        time.sleep(30)
if __name__=='__main__':main()
