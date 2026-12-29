import re
from datetime import datetime, timezone
from urllib.parse import urlsplit,urlunsplit
from .store import uid,now,log
from .security import flagged,suspicious
class DomainError(Exception): pass
def text(v,limit=12000): return str(v or '').strip()[:limit]
def valid_url(v):
    v=text(v,2000)
    if not v:return ''
    p=urlsplit(v)
    if p.scheme not in ('http','https') or not p.hostname or p.username or p.password:raise DomainError('Invalid job URL')
    return urlunsplit((p.scheme,p.netloc,p.path,p.query,''))
def score(job,profile,feedback=None):
    content=' '.join(str(job.get(k,'')) for k in ('title','description','location')).lower()
    def matches(k):return [x.strip() for x in str(profile.get(k,'')).split(',') if x.strip() and x.strip().lower() in content]
    skills,roles,locations=matches('skills'),matches('roles'),matches('locations')
    junior=bool(re.search(r'\b(intern|graduate|junior|entry.level|fresher|apprentice)\b',content))
    senior=bool(re.search(r'\b(senior|staff|principal|manager|[5-9]\+ years)\b',content))
    points=(35 if roles else 0)+min(len(skills)*8,32)+(13 if locations else 0)+(20 if junior else 0)-(45 if senior else 0)
    reasons=[*(f'Skill: {v}' for v in skills),*(f'Role: {v}' for v in roles),*(f'Location: {v}' for v in locations)]
    if junior:reasons.append('Early-career signal')
    if senior:reasons.append('Possible seniority mismatch')
    if job.get('stipend') is not None and job.get('stipend')!='':
        try:
            if float(job['stipend'])<float(profile.get('stipend',0)):points-=18;reasons.append('Below stipend preference')
        except (ValueError,TypeError):pass
    if feedback:
        for term,weight in feedback.items():
            if term.lower() in content:points+=weight;reasons.append(f'Preference: {term}')
    return dict(score=max(0,min(100,points)),reasons=reasons,method='Profile and feedback ranking; eligibility must be verified')
def classify(subject,body):
    t=(subject+' '+body).lower()
    for label,pattern in [('Rejection',r'not (?:be |been )?selected|unfortunately|regret to inform|not moving forward'),('Interview',r'interview|schedule a call|recruiter call'),('Assessment',r'assessment|coding test|take.home|online test'),('Receipt',r'application (received|submitted)|thank you for applying'),('Job lead',r'job alert|open position|new job|hiring')]:
        if re.search(pattern,t):return label
    return 'Other'
def job_from(data):
    title,company=text(data.get('title'),300),text(data.get('company'),300)
    if not title or not company:raise DomainError('Role and company required')
    return dict(id=uid(),title=title,company=company,source=text(data.get('source'),100) or 'Manual',location=text(data.get('location'),300),description=text(data.get('description')),url=valid_url(data.get('url')),deadline=text(data.get('deadline'),50),stipend=data.get('stipend'),applicationEmail=text(data.get('applicationEmail'),320),status='Discovered',notes='',documentIds=[],receipt='',createdAt=now())
def key(j):return tuple(text(j.get(k)).casefold() for k in ('company','title','location'))
def add_job(s,data):
    j=job_from(data)
    for old in s['jobs']:
        if (j['url'] and j['url']==old['url']) or key(j)==key(old):return old,False
    if flagged(j,('title','description','company')):j['securityFlag']='Needs security review';log(s,'Suspicious job text quarantined')
    s['jobs'].append(j);log(s,'Discovered '+j['title']+' at '+j['company']);return j,True
def find(s,group,id):
    for item in s[group]:
        if item['id']==id:return item
    raise DomainError('Record not found')
def date_value(value):
    value=text(value,60)
    try: datetime.fromisoformat(value.replace('Z','+00:00'))
    except ValueError:raise DomainError('Use an ISO date or date-time')
    return value
def import_snapshot(s,payload):
    if not isinstance(payload,dict):raise DomainError('Expected JSON object')
    totals=dict(jobs=0,messages=0,events=0)
    for field in totals:
        items=payload.get(field,[])
        if not isinstance(items,list) or len(items)>1000 or any(not isinstance(i,dict) for i in items):raise DomainError('Invalid '+field+' array (maximum 1000)')
    for j in payload.get('jobs',[]):
        _,created=add_job(s,j);totals['jobs']+=created
    for data in payload.get('messages',[]):
        subject=text(data.get('subject'),500)
        if not subject:continue
        ext=text(data.get('externalId'),300);sender=text(data.get('from'),500);date=text(data.get('date'),100);body=text(data.get('body'))
        if any((ext and m.get('externalId')==ext) or (m['subject'],m['from'],m['date'])==(subject,sender,date) for m in s['messages']):continue
        category=classify(subject,body);m=dict(id=uid(),externalId=ext,subject=subject,from_=sender,date=date or now(),body=body,source=text(data.get('source'),100) or 'Import',category=category,reviewed=False);m['from']=m.pop('from_');m.update({k:text(data.get(k),2000) for k in ('deadline','event_start','event_end','meetingUrl','threadId') if data.get(k)});
        if flagged(m,('subject','body','from')):m['securityFlag']='Needs security review';log(s,'Suspicious message quarantined')
        s['messages'].append(m);totals['messages']+=1
    for data in payload.get('events',[]):
        title=text(data.get('title'),300)
        ext=text(data.get('externalId'),300);gid=text(data.get('googleEventId'),300);cal=text(data.get('calendarId'),300)
        existing=next((e for e in s['events'] if (ext and e.get('externalId')==ext) or (gid and e.get('googleEventId')==gid and (not cal or not e.get('calendarId') or e.get('calendarId')==cal))),None)
        if data.get('status')=='cancelled':
            if existing:existing['status']='cancelled'
            continue
        if not title or not data.get('start'):continue
        start=date_value(data['start'])
        if not existing:existing=next((e for e in s['events'] if e['title']==title and e['start']==start),None)
        from .workflows import meeting_link,extract_meeting
        event=dict(externalId=ext,title=title,start=start,end=text(data.get('end'),60),notes=text(data.get('notes')),source=text(data.get('source'),100) or 'Import',meetingUrl=meeting_link(data.get('meetingUrl')) if data.get('meetingUrl') else extract_meeting(data.get('notes','')),location=text(data.get('location'),300),type=text(data.get('type'),50) or 'Meeting')
        for k in ('calendarId','calendar','googleEventId','status','transparency','my_response_status','allDay'):
            if k in data:event[k]=data[k]
        if data.get('source')=='Google Calendar':event['publishStatus']='Published'
        if existing:
            if data.get('source')=='Google Calendar' and existing.get('source')=='Google Calendar':existing.update(event)
            continue
        s['events'].append(dict(id=uid(),**event));totals['events']+=1
    log(s,'Imported '+', '.join(f'{n} {k}' for k,n in totals.items()));return totals
def propose(s,kind,payload):
    if kind not in ('create_task','create_event','prepare_job','remember','send_application_email'):raise DomainError('Unsupported action')
    if kind in ('create_task','create_event'):
        title=text(payload.get('title'),300)
        if not title:raise DomainError('Title required')
        from .workflows import meeting_link
        extra={'source_message_id':text(payload.get('source_message_id'),100)} if payload.get('source_message_id') else {}
        if kind=='create_task':
            payload={'title':title,'priority':payload.get('priority') if payload.get('priority') in ('high','normal','low') else 'normal','due':date_value(payload['due']) if payload.get('due') else '',**extra}
        else:
            payload={'title':title,'start':date_value(payload.get('start')),'end':date_value(payload['end']) if payload.get('end') else '', 'meetingUrl':meeting_link(payload.get('meetingUrl')),'location':text(payload.get('location'),300),'type':text(payload.get('type'),50) or 'Meeting','notes':text(payload.get('notes')),**extra}
            if payload['end']:
                start=datetime.fromisoformat(payload['start'].replace('Z','+00:00'));end=datetime.fromisoformat(payload['end'].replace('Z','+00:00'))
                if (start.tzinfo is None)!=(end.tzinfo is None) or end<start:raise DomainError('Invalid event times')
    elif kind=='prepare_job':
        j=find(s,'jobs',payload.get('job_id'))
        if flagged(j,('title','description','company')):raise DomainError('Job requires security review; create a verified clean listing manually')
        if j['status'] not in ('Discovered','Pending approval'):raise DomainError('Job cannot be prepared in its current state')
        ids=payload.get('documentIds',[])
        if not isinstance(ids,list) or any(not isinstance(i,str) for i in ids):raise DomainError('Invalid documents')
        for id in ids:find(s,'docs',id)
        payload=dict(job_id=j['id'],notes=text(payload.get('notes')),documentIds=ids)
    elif kind=='send_application_email':
        from .workflows import email_address
        j=find(s,'jobs',payload.get('job_id'))
        if j['status']!='Approved':raise DomainError('Approve the application packet first')
        recipient=email_address(j.get('applicationEmail'))
        if email_address(payload.get('to'))!=recipient:raise DomainError('Recipient must match the job’s verified email')
        subject=text(payload.get('subject'),300);body=text(payload.get('body'),12000)
        if not subject or not body or '\n' in subject or '\r' in subject:raise DomainError('Email requires a subject and body')
        ids=payload.get('documentIds',j['documentIds'])
        if not isinstance(ids,list) or any(i not in j['documentIds'] for i in ids):raise DomainError('Attachments must match the approved packet')
        payload=dict(job_id=j['id'],to=recipient,subject=subject,body=body,documentIds=ids)
    else:
        value=text(payload.get('value'),500)
        if not value:raise DomainError('Memory cannot be empty')
        payload={'value':value}
    a=dict(id=uid(),kind=kind,payload=payload,status='Pending',createdAt=now());s['approvals'].append(a);log(s,'Proposed '+kind.replace('_',' '));return a
def decide(s,id,approve):
    a=find(s,'approvals',id)
    if a['status']!='Pending':raise DomainError('Proposal already decided')
    p=a['payload'];kind=a['kind']
    if approve:
        if kind=='create_task':s['tasks'].append(dict(id=uid(),title=p['title'],due=p.get('due',''),priority=p.get('priority','normal'),source_message_id=p.get('source_message_id'),done=False))
        elif kind=='create_event':
            if p.get('end') and datetime.fromisoformat(p['end'].replace('Z','+00:00'))<datetime.fromisoformat(p['start'].replace('Z','+00:00')):raise DomainError('Event ends before start')
            s['events'].append(dict(id=uid(),**{k:p.get(k,'') for k in ('title','start','end','meetingUrl','location','type','notes','source_message_id')},source='Assistant'))
        elif kind=='prepare_job':
            j=find(s,'jobs',p['job_id'])
            if j['status'] not in ('Discovered','Pending approval'):raise DomainError('Job changed; prepare again')
            for doc in p['documentIds']:find(s,'docs',doc)
            j.update(notes=p['notes'],documentIds=p['documentIds'],status='Approved',approvedAt=now())
        elif kind=='remember':s['memories'].append(dict(id=uid(),value=p['value'],createdAt=now()))
    a['status']='Approved' if approve else 'Declined';a['decidedAt']=now();log(s,a['status']+' '+kind.replace('_',' '));return a
def confirm_submission(s,id,receipt):
    j=find(s,'jobs',id)
    if j['status']!='Approved':raise DomainError('Application must be approved first')
    if not text(receipt):raise DomainError('Submission confirmation required')
    j.update(status='Applied',receipt=text(receipt,1000),appliedAt=now());log(s,'Submission confirmed: '+j['company']);return j
def smart_actions(s):
    result=[]
    for m in s['messages']:
        if m.get('reviewed'):continue
        if flagged(m,('subject','body','from')):
            result.append(dict(message_id=m['id'],title='Suspicious content — manual review',category='Security review',description='No automatic proposals or scheduling from this message.'));continue
        if m['category']=='Other':continue
        typ=m['category']
        if typ in ('Interview','Assessment'):result.append(dict(message_id=m['id'],title='Review '+typ.lower()+': '+m['subject'],category=typ,description='Confirm the date and deadline from the source before scheduling.'))
        elif typ=='Receipt':result.append(dict(message_id=m['id'],title='Match receipt: '+m['subject'],category=typ,description='Review and match to the correct approved application.'))
        elif typ=='Rejection':result.append(dict(message_id=m['id'],title='Review application update: '+m['subject'],category=typ,description='Confirm employer and role before changing tracker status.'))
        else:result.append(dict(message_id=m['id'],title='Review job alert: '+m['subject'],category=typ,description='Import the relevant job listing URL and description.'))
    return result

def memory_context(s, query='', limit=18):
    """Retrieve relevant migrated memories plus stable user preferences."""
    terms=set(re.findall(r'[a-z0-9]{3,}',str(query).lower()))
    stop={'the','and','for','what','are','can','with','about','my','me','how','you','from'}
    terms-=stop
    def rank(m):
        words=set(re.findall(r'[a-z0-9]{3,}',m.get('value','').lower()))
        return (len(terms&words)*5 + (2 if m.get('pinned') else 0))
    return [m['value'] for m in sorted(s.get('memories',[]),key=rank,reverse=True)[:limit]]

def relevant_records(records, query, keys, limit=12):
    terms=set(re.findall(r'[a-z0-9]{3,}',str(query).lower()))-{'the','and','for','what','are','can','with','about','how','you','from'}
    def rank(x):
        words=set(re.findall(r'[a-z0-9]{3,}',' '.join(str(x.get(k,'')) for k in keys).lower()))
        return len(terms&words)
    return sorted(records,key=rank,reverse=True)[:limit]
