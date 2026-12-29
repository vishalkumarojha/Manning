#!/usr/bin/env python3
"""Read-only Google snapshot and public job-board importer. Never sends or applies."""
import base64, argparse, datetime as dt, json, pathlib, re, urllib.request
from html import unescape
ROOT=pathlib.Path(__file__).resolve().parent
SCOPES=['https://www.googleapis.com/auth/gmail.readonly','https://www.googleapis.com/auth/calendar.readonly']
QUERY='newer_than:30d (subject:interview OR subject:application OR subject:assessment OR subject:job OR subject:recruiter OR subject:hiring OR subject:offer)'
def plain(value):
    return unescape(re.sub(r'<[^>]+>',' ',str(value or '')))
def mail_body(payload):
    plain_parts=[];html_parts=[]
    def walk(part):
        if part.get('filename') or part.get('body',{}).get('attachmentId'):return
        mime=part.get('mimeType','')
        raw=part.get('body',{}).get('data')
        if raw and mime in ('text/plain','text/html'):
            try:
                value=base64.urlsafe_b64decode(raw+'='*(-len(raw)%4)).decode('utf-8','replace')
                (plain_parts if mime=='text/plain' else html_parts).append(value if mime=='text/plain' else plain(value))
            except (ValueError,TypeError):pass
        for child in part.get('parts',[]):walk(child)
    walk(payload)
    return ('\n'.join(plain_parts or html_parts))[:12000]
def paged(request_factory,limit=1000):
    collected=[];token=None
    while True:
        page=request_factory(token).execute()
        collected.extend(page.get('items',page.get('messages',[])))
        token=page.get('nextPageToken')
        if not token or len(collected)>=limit:return collected[:limit]
def get_json(url):
    with urllib.request.urlopen(url,timeout=20) as response: return json.load(response)
def scan_board(spec):
    provider,slug,company=spec.split(':',2)
    if not re.fullmatch(r'[A-Za-z0-9_-]+',slug): raise ValueError('Invalid board slug')
    if provider=='greenhouse':
        items=get_json(f'https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true')['jobs']
        return [dict(title=j['title'],company=company,location=j.get('location',{}).get('name',''),description=plain(j.get('content')),url=j['absolute_url'],source='Greenhouse') for j in items]
    if provider=='lever':
        items=get_json(f'https://api.lever.co/v0/postings/{slug}?mode=json')
        return [dict(title=j['text'],company=company,location=j.get('categories',{}).get('location',''),description=plain(j.get('descriptionPlain')),url=j['hostedUrl'],source='Lever') for j in items]
    raise ValueError('Provider must be greenhouse or lever')
def google_sync(args):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build
    token=ROOT/'token.json'; credentials=ROOT/'credentials.json'
    creds=Credentials.from_authorized_user_file(str(token),SCOPES) if token.exists() else None
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token: creds.refresh(Request())
        else:
            if getattr(args,'noninteractive',False): raise RuntimeError('OAuth token needs interactive renewal; run local/sync.py --google')
            if not credentials.exists(): raise FileNotFoundError('Place your Google desktop OAuth credentials at local/credentials.json')
            creds=InstalledAppFlow.from_client_secrets_file(str(credentials),SCOPES).run_local_server(port=0)
        token.write_text(creds.to_json()); token.chmod(0o600)
    gmail=build('gmail','v1',credentials=creds)
    hits=gmail.users().messages().list(userId='me',q=args.query,maxResults=args.limit).execute().get('messages',[])
    messages=[]
    for item in hits:
        message=gmail.users().messages().get(userId='me',id=item['id'],format='full').execute()
        headers={h['name'].lower():h['value'] for h in message.get('payload',{}).get('headers',[])}
        messages.append(dict(externalId='gmail:'+item['id'],subject=headers.get('subject','(No subject)'),from_=headers.get('from',''),date=dt.datetime.fromtimestamp(int(message.get('internalDate','0'))/1000,dt.timezone.utc).isoformat(),body=mail_body(message.get('payload',{})) or message.get('snippet',''),source='Gmail',threadId=message.get('threadId','')))
        messages[-1]['from']=messages[-1].pop('from_')
    calendar=build('calendar','v3',credentials=creds)
    now=dt.datetime.now(dt.timezone.utc)
    calendars=paged(lambda token:calendar.calendarList().list(pageToken=token,maxResults=250),100)
    events=[]
    for cal in calendars:
        if not (cal.get('primary') or cal.get('selected')):continue
        cid=cal['id']
        items=paged(lambda token:calendar.events().list(calendarId=cid,timeMin=now.isoformat(),timeMax=(now+dt.timedelta(days=60)).isoformat(),singleEvents=True,showDeleted=True,orderBy='startTime',maxResults=250,pageToken=token),1000)
        for e in items:
            start=e.get('start',{});end=e.get('end',{})
            events.append(dict(externalId='calendar:'+cid+':'+e['id'],googleEventId=e['id'],calendarId=cid,calendar=cal.get('summary','Google Calendar'),title=e.get('summary','Untitled'),start=start.get('dateTime') or start.get('date'),end=end.get('dateTime') or end.get('date'),notes=e.get('description',''),meetingUrl=e.get('hangoutLink',''),location=e.get('location',''),source='Google Calendar',status=e.get('status','confirmed'),transparency=e.get('transparency','opaque'),allDay=bool(start.get('date')),my_response_status=next((a.get('responseStatus') for a in e.get('attendees',[]) if a.get('self')),None)))
    return messages,events
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--google',action='store_true',help='Sync bounded Gmail message bodies and upcoming calendar events')
    p.add_argument('--board',action='append',default=[],help='provider:slug:company (repeatable)')
    p.add_argument('--query',default=QUERY,help='Gmail search query')
    p.add_argument('--limit',type=int,default=50,choices=range(1,101),metavar='1-100')
    p.add_argument('--out',type=pathlib.Path,default=ROOT/'snapshot.json')
    args=p.parse_args()
    if not args.google and not args.board:p.error('Specify --google or at least one --board')
    jobs=[];messages=[];events=[]
    if args.google:messages,events=google_sync(args)
    for board in args.board:jobs.extend(scan_board(board))
    args.out.write_text(json.dumps(dict(jobs=jobs,messages=messages,events=events),ensure_ascii=False,indent=2),encoding='utf-8')
    args.out.chmod(0o600)
    print(f'Saved {len(jobs)} jobs, {len(messages)} messages, {len(events)} events to {args.out}. Import into Sources.')
if __name__=='__main__':main()
