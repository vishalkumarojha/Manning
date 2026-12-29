"""Bounded automation: source scan, actionable inbox proposals, approved external actions."""
import re, datetime as dt
from .domain import DomainError,text,valid_url,score,propose,find
from .store import now,log
from .security import flagged
def email_address(value):
    value=text(value,320)
    if not re.fullmatch(r'[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+',value):raise DomainError('A verified employer application email is required')
    return value
def meeting_link(value):
    if not value:return ''
    v=valid_url(value)
    if not v.startswith('https://'):raise DomainError('Meeting links must use HTTPS')
    return v
def extract_meeting(body):
    for x in re.findall(r'https://[^\s<>"]+',body or ''):
        x=x.rstrip('.,;)]')
        from urllib.parse import urlsplit
        host=urlsplit(x).hostname or ''
        if host in ('meet.google.com','teams.microsoft.com','teams.live.com','zoom.us','webex.com') or host.endswith(('.zoom.us','.webex.com')):
            return meeting_link(x)
    return ''
def inbox_proposals(s):
    created=[]
    for msg in s['messages']:
        cat=msg['category'];key='inbox:'+msg['id']
        if flagged(msg,('subject','body','from')) or msg.get('reviewed') or cat=='Other' or any(a.get('automation_key')==key for a in s['approvals']):continue
        due=msg.get('deadline','')
        data={'title':f'{cat}: {msg["subject"]}','priority':'high' if cat in ('Interview','Assessment') else 'normal','source_message_id':msg['id'],'due':due}
        try:
            if cat=='Interview' and msg.get('event_start'):
                a=propose(s,'create_event',{'title':msg['subject'],'start':msg['event_start'],'end':msg.get('event_end',''),'meetingUrl':msg.get('meetingUrl') or extract_meeting(msg.get('body','')),'type':'Interview','notes':'Verify the source invitation before attending.','source_message_id':msg['id']})
            else:a=propose(s,'create_task',data)
        except DomainError:
            a=propose(s,'create_task',{'title':f'Review {cat.lower()}: {msg["subject"]}','priority':'high','source_message_id':msg['id']})
        a['automation_key']=key;created.append(a)
    return created
def job_candidates(s,min_score=60):
    queued={a['payload'].get('job_id') for a in s['approvals'] if a['kind']=='prepare_job'}
    candidates=[(j,score(j,s['profile'],s.get('feedback',{}))) for j in s['jobs'] if j['status']=='Discovered' and j['id'] not in queued and not flagged(j,('title','description','company'))]
    return [item for item in sorted(candidates,key=lambda x:x[1]['score'],reverse=True) if item[1]['score']>=min_score][:min(10,max(1,int(s['profile'].get('target',10))))]
def auto_prepare(s,drafts):
    made=[]
    for j,r in job_candidates(s,s.get('automation',{}).get('min_score',60)):
        draft=drafts.get(j['id'])
        if draft is None:continue
        a=propose(s,'prepare_job',{'job_id':j['id'],'notes':draft,'documentIds':[]});a['automation_key']='prepare:'+j['id'];a['automatic']=True;made.append(a)
    return made
def ics(event):
    def escape(x):return str(x or '').replace('\\','\\\\').replace('\r','').replace('\n','\\n').replace(',','\\,').replace(';','\\;')
    def stamp(value):
        d=dt.datetime.fromisoformat(value.replace('Z','+00:00'))
        if d.tzinfo is None:return d.strftime('%Y%m%dT%H%M%S')
        return d.astimezone(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    lines=['BEGIN:VCALENDAR','VERSION:2.0','PRODID:-//Manning//Personal calendar//EN','BEGIN:VEVENT','UID:'+event['id']+'@manning.local','DTSTAMP:'+stamp(now()),'DTSTART:'+stamp(event['start']),'SUMMARY:'+escape(event['title'])]
    if event.get('end'):lines.append('DTEND:'+stamp(event['end']))
    if event.get('meetingUrl'):lines.append('URL:'+escape(event['meetingUrl']))
    if event.get('location'):lines.append('LOCATION:'+escape(event['location']))
    if event.get('notes'):lines.append('DESCRIPTION:'+escape(event['notes']))
    return '\r\n'.join(lines+['END:VEVENT','END:VCALENDAR',''])
