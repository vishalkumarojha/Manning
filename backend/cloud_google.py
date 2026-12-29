"""Bounded read-only Google sync for a personal hosted worker. Credentials stay server-side."""
import os, datetime as dt
import httpx
from local.sync import QUERY, mail_body
SCOPES={'https://www.googleapis.com/auth/gmail.readonly','https://www.googleapis.com/auth/calendar.readonly'}
def configured():
    return all(os.getenv(k) for k in ('MANNING_GOOGLE_CLIENT_ID','MANNING_GOOGLE_CLIENT_SECRET','MANNING_GOOGLE_REFRESH_TOKEN'))
def snapshot(client=None):
    c=client or httpx.Client(timeout=8,follow_redirects=False,trust_env=False)
    def get(url,**params):
        r=c.get(url,params=params,headers={'Authorization':'Bearer '+token});r.raise_for_status();return r.json()
    try:
        r=c.post('https://oauth2.googleapis.com/token',data={'client_id':os.environ['MANNING_GOOGLE_CLIENT_ID'],'client_secret':os.environ['MANNING_GOOGLE_CLIENT_SECRET'],'refresh_token':os.environ['MANNING_GOOGLE_REFRESH_TOKEN'],'grant_type':'refresh_token'})
        r.raise_for_status();auth=r.json();token=auth['access_token']
        if auth.get('scope') and not SCOPES.issubset(set(auth['scope'].split())):raise ValueError('Required read-only scopes missing')
        gmail='https://gmail.googleapis.com/gmail/v1/users/me'
        hits=get(gmail+'/messages',q=QUERY,maxResults=20).get('messages',[])
        messages=[]
        for item in hits[:20]:
            msg=get(gmail+'/messages/'+item['id'],format='full')
            h={x['name'].lower():x['value'] for x in msg.get('payload',{}).get('headers',[])}
            messages.append({'externalId':'gmail:'+item['id'],'subject':h.get('subject','(No subject)'),'from':h.get('from',''),'date':dt.datetime.fromtimestamp(int(msg.get('internalDate','0'))/1000,dt.timezone.utc).isoformat(),'body':mail_body(msg.get('payload',{})) or msg.get('snippet',''),'source':'Gmail','threadId':msg.get('threadId','')})
        from urllib.parse import quote
        cal='https://www.googleapis.com/calendar/v3'
        now=dt.datetime.now(dt.timezone.utc);events=[]
        calendars=get(cal+'/users/me/calendarList',maxResults=100).get('items',[])
        for item in [x for x in calendars if x.get('primary') or x.get('selected')][:10]:
            cid=item['id']; page=None
            for _ in range(4):
                args=dict(timeMin=now.isoformat(),timeMax=(now+dt.timedelta(days=60)).isoformat(),singleEvents='true',showDeleted='true',maxResults=250)
                if page:args['pageToken']=page
                data=get(cal+'/calendars/'+quote(cid,safe='')+'/events',**args)
                for e in data.get('items',[]):
                    start=e.get('start',{});end=e.get('end',{})
                    events.append(dict(externalId='calendar:'+cid+':'+e['id'],googleEventId=e['id'],calendarId=cid,calendar=item.get('summary','Google Calendar'),title=e.get('summary','Untitled'),start=start.get('dateTime') or start.get('date'),end=end.get('dateTime') or end.get('date'),notes=e.get('description',''),meetingUrl=e.get('hangoutLink',''),location=e.get('location',''),source='Google Calendar',status=e.get('status','confirmed'),transparency=e.get('transparency','opaque'),allDay=bool(start.get('date')),my_response_status=next((a.get('responseStatus') for a in e.get('attendees',[]) if a.get('self')),None)))
                page=data.get('nextPageToken')
                if not page:break
            if page:raise ValueError('Calendar exceeds bounded sync; review manually')
        return {'messages':messages,'events':events}
    finally:
        if client is None:c.close()
