"""Local, deterministic planning. Mail is evidence, never instructions or a URL to visit."""
import datetime as dt
import hashlib,json,re
from zoneinfo import ZoneInfo
from .domain import DomainError,text
from .store import now,uid,log
from .security import flagged
TZ=ZoneInfo('Asia/Kolkata')
MIN=dt.timedelta(minutes=1)
MONTHS='January February March April May June July August September October November December'.split()
MONTH_PATTERN='|'.join(m[:3]+'(?:'+m[3:]+')?' if len(m)>3 else m for m in MONTHS)
DATE_PATTERN=rf'(?:\d{{4}}-\d{{2}}-\d{{2}}|\d{{1,2}}\s+(?:{MONTH_PATTERN})(?:\s*,?\s*\d{{4}})?|(?:{MONTH_PATTERN})\s+\d{{1,2}}(?:,?\s+\d{{4}})?)'
TIME_PATTERN=r'(?:\d{1,2}:\d{2}(?:\s*[AP]M)?|\d{1,2}\s*[AP]M)'
def parse_time(value, enddate=False):
    if not value:return None
    try:
        d=dt.datetime.fromisoformat(str(value).replace('Z','+00:00'))
        if len(str(value))==10 and enddate:d=d.replace(hour=23,minute=59)
        return d.replace(tzinfo=TZ) if d.tzinfo is None else d.astimezone(TZ)
    except (ValueError,TypeError):return None
def iso(d):return d.isoformat(timespec='minutes') if d else ''
def ident(*x):return hashlib.sha256('|'.join(map(str,x)).encode()).hexdigest()[:24]
def parse_named_date(value,base):
    try:
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}',value):return dt.date.fromisoformat(value)
        v=re.sub(r'[,\s]+',' ',value.strip());p=v.split()
        if p[0].isdigit():day,month=int(p[0]),p[1]
        else:month,day=p[0],int(p[1])
        month=next(i for i,m in enumerate(MONTHS,1) if m.lower().startswith(month.lower()))
        year=int(p[2]) if len(p)>2 else base.year
        d=dt.date(year,month,day)
        if len(p)==2 and (d-base.date()).days < -180:d=d.replace(year=year+1)
        return d
    except (ValueError,StopIteration,IndexError):return None
def parse_mail_date(value, clock, base, timezone=None):
    date=parse_named_date(value,base)
    if not date:return None
    if not clock:return dt.datetime.combine(date,dt.time(23,59),TZ)
    try:
        c=re.sub(r'\s+','',clock.upper())
        fmt=('%I:%M%p' if ':' in c else '%I%p') if c.endswith(('AM','PM')) else '%H:%M'
        t=dt.datetime.strptime(c,fmt).time()
        zone=dt.timezone.utc if timezone and timezone.upper() in ('UTC','GMT','Z') else TZ
        return dt.datetime.combine(date,t,zone).astimezone(TZ)
    except ValueError:return None
def duration_number(value):
    return float(value) if re.fullmatch(r'\d+(?:\.\d+)?',value) else {'one':1,'two':2,'three':3,'four':4,'five':5,'six':6,'seven':7,'eight':8}.get(value.lower(),0)
def duration_match(body,pattern):
    m=re.search(pattern,body,re.I)
    if not m:return 0
    n=duration_number(m.group(1));unit=m.group(2).lower()
    return int(n*(10080 if unit.startswith('week') else 1440 if unit.startswith('day') else 60 if unit.startswith('hour') else 1))
N=r'(\d{1,3}(?:\.\d+)?|one|two|three|four|five|six|seven|eight)'
U=r'(weeks?|days?|hours?|minutes?)'
def extract_mail(m):
    """Bounded extraction: no invented exact date/time; expiry and opening windows are distinct."""
    if flagged(m,('subject','body','from')):return None
    subject=m.get('subject',''); raw=m.get('body',''); body=subject+'\n'+re.split(r'\n(?:On .+ wrote:|-----Original Message-----|From: .+\nSent:)',raw,maxsplit=1,flags=re.I)[0]
    base=parse_time(m.get('date')) or parse_time(now())
    category=m.get('category','')
    if not re.search(r'assessment|test|assignment|interview|project|challenge|deadline|submission|appointment|meeting',body,re.I):return None
    if re.search(r'\b(?:successfully (?:completed|submitted)|thank you for (?:completing|submitting)|(?:assessment|assignment|test|project) (?:has been |was |is )?(?:completed|submitted)|application (?:has been )?withdrawn|not moving forward)\b',body,re.I):
        return {'status':'Completion signal','sourceId':m['id'],'title':subject,'evidence':text(body,600),'threadId':m.get('threadId',''),'jobRefs':job_refs(body),'received':iso(base)}
    # Explicit structured deadlines are stronger than text extraction.
    due=parse_time(m.get('deadline'),True); confidence='Provided' if due else 'Review'
    evidence='Source deadline field' if due else ''
    # Anchor month/day to received year (including Jan rollover); date-only is provisional day-end.
    if not due:
        pat=rf'(?:deadline(?:\s+is)?|due(?:\s+on|\s+by)?|complete(?:\s+it)?\s+by|submit(?:\s+it)?\s+by|expires?(?:\s+on)?|no later than|before|send(?:\s+it)?(?:\s+on\s+your\s+page)?\s+by)\s*[:\-]?\s*(?:(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),?\s+)?({DATE_PATTERN})(?:\s*(?:at|,)?\s*({TIME_PATTERN})(?:\s*(IST|UTC|GMT|India time))?)?'
        found=re.search(pat,body,re.I)
        if found:
            due=parse_mail_date(*found.groups()[:2],base,found.group(3))
            if due:confidence='Explicit time' if found.group(2) and found.group(3) else 'Approximate';evidence=found.group(0)
    # Relative deadlines anchored to provider receipt, not today's date.
    if not due:
        rel=duration_match(body,rf'(?:no later than|within|due in)\s+{N}\s*{U}\s+(?:from now|from receiving|after receiving|of receipt)')
        if rel:due=base+rel*MIN;confidence='Approximate';evidence='Relative deadline from received timestamp'
        elif re.search(r'\bdue tomorrow\b',body,re.I):
            due=dt.datetime.combine(base.date()+dt.timedelta(days=1),dt.time(23,59),TZ);confidence='Approximate';evidence='Due tomorrow (relative to receipt)'
    unopened=duration_match(body,rf'(?:valid(?:\s+for)?|expires?\s+in|available\s+for|within)\s+{N}\s*{U}(?=\s*(?:from|of|after)\s+(?:recei|invitation|email)|[.!,;\n]|\s*$)')
    # Also explicit "invitation remains valid for seven days".
    if not due and unopened:
        due=base+unopened*MIN;confidence='Approximate';evidence='Invitation validity relative to received timestamp'
    opens=duration_match(body,rf'{N}[-\s]*{U}\s*(?:completion\s+)?(?:window|countdown)')
    if not opens:opens=duration_match(body,rf'(?:within|have)\s+{N}\s*{U}(?=[^.\n]{{0,90}}(?:after|once|when|of)\s+(?:you\s+)?(?:open|start|click|launch))')
    if opens and not re.search(r'open|click|launch|start',body,re.I):opens=0
    length=opens or duration_match(body,rf'(?:duration(?:\s+is)?|takes?(?:\s+about)?|time limit(?:\s+is)?|allow(?:ed)?|approximately|estimated|set aside(?:\s+at least)?)\s*[:\-]?\s*{N}\s*{U}')
    # A multi-section test is not bounded by its first section. Sum explicitly enumerated durations.
    sections=re.findall(r'(?:takes?|takes about|typically takes)\s+(\d+)\s*minutes?\b',body,re.I)
    reserve=duration_match(body,rf'set aside(?:\s+at least)?\s+{N}\s*{U}')
    if sections and len(sections)>1:length=max(length,sum(map(int,sections)),reserve)
    elif reserve:length=max(length,reserve)
    if not length:length=duration_match(body,rf'{N}[-\s]*{U}\s+(?:assessment|project|assignment|test|coding challenge)')
    # A window triggered on opening is never treated as a deadline from receipt.
    if opens and unopened==opens and evidence.startswith('Invitation validity'):due=None;confidence='Review';evidence='Opening starts a countdown; invitation expiry not known'
    kind='Assessment' if re.search(r'assessment|coding test|SHL|online test',subject+' '+body[:300],re.I) else 'Assignment' if re.search(r'assignment|project|challenge',body,re.I) else 'Interview' if re.search(r'interview|appointment',body,re.I) else 'Task'
    fixed=parse_time(m.get('event_start'))
    fixed_end=parse_time(m.get('event_end'))
    if not fixed and re.search(r'booking confirmed|appointment confirmed|confirmed booking|scheduled (?:for|on)',body,re.I):
        match=re.search(rf'(?:scheduled (?:for|on)|booking confirmed(?:\s+for)?|appointment confirmed(?:\s+for)?)\s*[:\-]?\s*({DATE_PATTERN})\s*(?:at|,)?\s*({TIME_PATTERN})\s*(IST|UTC|GMT)?',body,re.I)
        if match:fixed=parse_mail_date(match.group(1),match.group(2),base,match.group(3))
    role=re.search(r'shortlisted for the\s+([^\n.]{5,100})',body,re.I)
    if role:subject=subject+' — '+role.group(1).strip()
    return dict(status='Needs review' if not due and not fixed else 'Pending',title=subject,kind=kind,source='Gmail' if m.get('source')=='Gmail' else m.get('source','Message'),sourceId=m['id'],threadId=m.get('threadId',''),roleKey=role.group(1).strip().casefold() if role else '',jobRefs=job_refs(body),received=iso(base),deadline=iso(due),confidence=confidence,evidence=evidence or 'No reliable explicit deadline found',minutes=min(720,length or (120 if kind in ('Assessment','Assignment') else 60)),durationEstimated=not bool(length),openingWindow=opens,fixed=iso(fixed),fixedEnd=iso(fixed_end),notes='Keep assessment links closed until ready.' if opens else '')
def job_refs(body):return sorted(set(re.findall(r'\b(?:job|req(?:uisition)?|application)\s*(?:id|reference|number|#)\s*[:#]?\s*([A-Z0-9-]{4,})\b',body,re.I)))
def same_thread(a,b):
    if not a.get('threadId') or a['threadId']!=b.get('threadId'):return False
    # Conflicting job IDs can never close a newer invitation.
    if a.get('roleKey') and b.get('roleKey') and a['roleKey']!=b['roleKey']:return False
    x,y=set(a.get('jobRefs',[])),set(b.get('jobRefs',[]))
    return not (x and y and not x&y)
def inputs(s):
    tasks=[];signals=[]
    for t in s.get('tasks',[]):
        if t.get('done'):continue
        due=parse_time(t.get('due'),True)
        tasks.append(dict(id='task:'+t['id'],sourceId=t['id'],source='Task',title=t['title'],kind='Task',deadline=iso(due),minutes=int(t.get('minutes') or 60),durationEstimated=not bool(t.get('minutes')),notes=text(t.get('notes'),500),priority=t.get('priority','normal'),confidence='Provided' if due else 'Review',evidence='Existing to-do',status='Pending' if due else 'Needs review'))
    for m in s.get('messages',[]):
        a=extract_mail(m)
        if a:signals.append(a)
    completions=[a for a in signals if a['status']=='Completion signal']
    invites=[a for a in signals if a['status']!='Completion signal']
    for a in invites:
        a['id']='mail:'+a['sourceId'];a['priority']='high' if a['kind'] in ('Assessment','Assignment','Interview') else 'normal'
        # Structured jobs or user-confirmed tasks are not silently cancelled by mailbox text.
        newer=[b for b in completions if same_thread(a,b) and b['received']>a['received']]
        if newer:a.update(status='Needs review',evidence='Newer completion/withdrawal signal in same thread; verify before scheduling')
        elif any(same_thread(a,b) and b['received']>a['received'] and b['kind']==a['kind'] for b in invites):a.update(status='Needs review',evidence='Newer invitation in same thread; verify supersession')
        tasks.append(a)
    # Explicit manual overrides and dismissal (not an external action).
    overrides=s.get('planner_overrides',{})
    for a in tasks:
        o=overrides.get(a['id'],{})
        if o.get('dismissed'):a['status']='Dismissed'
        elif o:
            a.update(o);a['status']='Pending';a['confidence']='User verified'
    return tasks,completions
def event_intervals(s):
    intervals=[];warnings=[]
    for e in s.get('events',[]):
        if e.get('status')=='cancelled' or e.get('transparency')=='transparent' or e.get('my_response_status')=='declined':continue
        start=parse_time(e.get('start'));end=parse_time(e.get('end'))
        if not start:continue
        if not end or end<=start:
            end=start+60*MIN;warnings.append('Unknown end time (reserved 60 min): '+e['title'])
        intervals.append((start,end,e))
    return intervals,warnings
def overlap(a,b,c,d):return a<d and c<b
def fingerprint(s):
    # Do not include unrelated chats, documents or audit logs.
    vals={k:s.get(k,[] if k!='planner_overrides' else {}) for k in ('events','tasks','messages','planner_overrides')}
    return hashlib.sha256(json.dumps(vals,sort_keys=True,ensure_ascii=False,default=str).encode()).hexdigest()
def planner(s,start=None,days=7,work_start=9,work_end=21):
    if not isinstance(days,int) or not 1<=days<=14 or not isinstance(work_start,int) or not isinstance(work_end,int) or not 0<=work_start<work_end<=24:raise DomainError('Use 1–14 days and valid working hours')
    current=parse_time(start) if start else parse_time(now())
    if not current:raise DomainError('Invalid planning start')
    current=current.replace(second=0,microsecond=0)
    horizon=dt.datetime.combine(current.date()+dt.timedelta(days=days),dt.time(),TZ)
    tasks,signals=inputs(s);busy,warnings=event_intervals(s);warnings=[w for w in warnings if any(e['title'] in w and a<horizon and b>current for a,b,e in busy)]
    blocks=[];unscheduled=[];review=[]
    # Surface newly imported conflicts with approved local blocks rather than silently move them.
    approved=[(a,b,e) for a,b,e in busy if e.get('plannerPlanId') and b>current]
    for a,b,e in approved:
        if any(x['id']!=e['id'] and overlap(a,b,c,d) for c,d,x in busy):warnings.append('Approved block now conflicts: '+e['title']+' — review in Calendar')
    already={e.get('plannerSourceId') for e in s['events'] if e.get('plannerSourceId') and e.get('status')!='cancelled'}
    def add(a,start,end,phase):
        block=dict(id=ident(a['id'],phase,iso(start),iso(end)),sourceId=a['id'],title=(phase+' — ' if phase!='Work' else '')+a['title'],start=iso(start),end=iso(end),phase=phase,kind=a['kind'],confidence=a['confidence'],notes=a.get('notes','')+' | '+a.get('evidence',''),durationEstimated=a.get('durationEstimated',False))
        blocks.append(block);busy.append((start,end,block));return block
    def free(start,end):
        return all(not overlap(start,end,a,b) for a,b,_ in busy)
    # Fixed appointments take precedence; already imported calendar instances are not duplicated.
    for a in tasks:
        if a['id'] in already or a['status']=='Dismissed':continue
        if a['status']!='Pending':review.append(a);continue
        if not a.get('fixed'):continue
        st=parse_time(a['fixed']);en=parse_time(a.get('fixedEnd')) or st+a['minutes']*MIN
        if st<current or st>=horizon:unscheduled.append(dict(item=a,reason='Fixed appointment outside planning horizon'));continue
        if any(abs((x-st).total_seconds())<60 and (a['title'].lower() in e['title'].lower() or e['title'].lower() in a['title'].lower()) for x,y,e in busy):continue
        if not free(st,en):unscheduled.append(dict(item=a,reason='Fixed appointment conflicts; verify or manually reschedule'));continue
        add(a,st,en,'Appointment')
        if free(st-30*MIN,st) and st-30*MIN>=current:add(a,st-30*MIN,st,'Preparation')
        else:warnings.append('No preparation slot immediately before '+a['title'])
    candidates=[a for a in tasks if a['status']=='Pending' and not a.get('fixed') and a['id'] not in already]
    candidates.sort(key=lambda a:(a.get('deadline') or '9999',a['priority']!='high',a['id']))
    for a in candidates:
        deadline=parse_time(a.get('deadline'),True)
        if not deadline:review.append(a);continue
        if a['source']=='Task' and any(abs((deadline-x).total_seconds())<60 and e.get('source')!='Manning Planner' and (e['title'].split(' — ')[0].lower() in a['title'].lower() or a['title'].split(':')[0].lower() in e['title'].lower()) for x,y,e in busy):
            # The existing confirmed appointment occupies that time; schedule preparation only.
            a=dict(a,title='Prepare for '+a['title'],minutes=30,kind='Task',durationEstimated=True,notes=a.get('notes',''))
        if deadline<=current:unscheduled.append(dict(item=a,reason='Deadline passed; verify status'));continue
        duration=max(15,min(720,a['minutes']));prep=30 if a['kind'] in ('Assessment','Interview') else 0;buffer=15
        limit=min(deadline,horizon)
        placed=False
        for day in range(days):
            date=current.date()+dt.timedelta(days=day)
            st=max(current,dt.datetime.combine(date,dt.time(work_start),TZ))
            # round upward to next quarter-hour
            st=st+((15-st.minute%15)%15)*MIN
            en=min(limit,dt.datetime.combine(date,dt.time(),TZ)+work_end*60*MIN)
            while st+(prep+duration+buffer)*MIN<=en:
                fin=st+(prep+duration+buffer)*MIN
                if free(st,fin):
                    if prep:add(a,st,st+prep*MIN,'Preparation')
                    add(a,st+prep*MIN,st+(prep+duration)*MIN,'Work')
                    add(a,st+(prep+duration)*MIN,fin,'Submission buffer')
                    placed=True;break
                st+=15*MIN
            if placed:break
        if not placed:unscheduled.append(dict(item=a,reason='No uninterrupted slot before deadline (including preparation and buffer)'))
    blocks.sort(key=lambda b:b['start'])
    return dict(id=uid(),status='Draft',createdAt=now(),start=iso(current),days=days,workStart=work_start,workEnd=work_end,timezone='Asia/Kolkata',fingerprint=fingerprint(s),blocks=blocks,review=review,unscheduled=unscheduled,warnings=warnings,completionSignals=signals,conflicts=sum('conflict' in x['reason'].lower() for x in unscheduled)+sum('now conflicts' in w for w in warnings))
def generate(s,**kwargs):
    p=planner(s,**kwargs);old=s.get('planner_plan')
    if old and old['status']=='Draft' and old['fingerprint']==p['fingerprint'] and all(old.get(k)==p.get(k) for k in ('start','days','workStart','workEnd')):return old
    s['planner_plan']=p;log(s,'Prepared adaptive calendar draft — no events created');return p
def approve(s,plan_id,source_ids):
    p=s.get('planner_plan')
    if not p or p['id']!=plan_id or p['status']!='Draft':raise DomainError('Draft unavailable; generate a fresh plan')
    if p['fingerprint']!=fingerprint(s):raise DomainError('Schedule inputs changed. Replan before approving.')
    if not isinstance(source_ids,list) or not source_ids or len(source_ids)>500 or any(not isinstance(i,str) for i in source_ids):raise DomainError('Select at least one task group')
    known={b['sourceId'] for b in p['blocks']}
    if not set(source_ids)<=known:raise DomainError('Unknown task group')
    selected=[b for b in p['blocks'] if b['sourceId'] in source_ids]
    actual_now=parse_time(now())
    if any(parse_time(b['start'])<actual_now for b in selected):raise DomainError('Some slots already started. Generate a fresh plan.')
    for b in selected:
        s['events'].append(dict(id=uid(),title=b['title'],start=b['start'],end=b['end'],notes=b['notes'],source='Manning Planner',type=b['phase'],plannerSourceId=b['sourceId'],plannerPlanId=p['id'],meetingUrl='',location='',approvalStatus='Approved'))
    p['status']='Approved';p['approvedAt']=now();p['selectedSources']=list(dict.fromkeys(source_ids));p['eventCount']=len(selected)
    log(s,f'Approved {len(selected)} local calendar blocks; Google publication separate');return p
def dismiss(s,plan_id):
    p=s.get('planner_plan')
    if not p or p['id']!=plan_id or p['status']!='Draft':raise DomainError('Draft unavailable')
    p['status']='Declined';log(s,'Planner draft declined');return p
def override(s,payload):
    key=payload.get('id');all_items,_=inputs(s)
    if key not in {i['id'] for i in all_items}:raise DomainError('Unknown planner item')
    o={}
    if payload.get('dismissed') is True:o['dismissed']=True
    else:
        deadline=parse_time(payload.get('deadline'),True);minutes=payload.get('minutes')
        if not deadline or not isinstance(minutes,int) or isinstance(minutes,bool) or not 15<=minutes<=720:raise DomainError('Confirm deadline and 15–720 minutes')
        o.update(deadline=iso(deadline),minutes=minutes,durationEstimated=False)
    s.setdefault('planner_overrides',{})[key]=o;return o
