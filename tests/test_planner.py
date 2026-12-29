import datetime as dt, tempfile, unittest
from pathlib import Path
from fastapi.testclient import TestClient
from backend.store import default_state
from backend.planner import extract_mail,planner,parse_time,approve,generate,TZ,overlap
from backend.domain import import_snapshot,DomainError
from backend.main import create_app
from local.sync import mail_body
import base64
BASE='2031-12-29T08:00:00+05:30'
def msg(i,subject,body,date=BASE,thread=''):
    return dict(id=i,subject=subject,body=body,date=date,threadId=thread,source='Gmail',category='Assessment')
class PlannerTests(unittest.TestCase):
    def test_shl_open_window(self):
        a=extract_mail(msg('a','SHL assessment','Your invitation is valid for seven days. Opening the link starts a four-hour completion window.'))
        self.assertEqual(a['openingWindow'],240);self.assertEqual(a['minutes'],240)
        self.assertEqual(a['deadline'],'2032-01-05T08:00+05:30')
        self.assertEqual(a['confidence'],'Approximate')
    def test_open_window_without_expiry(self):
        a=extract_mail(msg('a','Assessment','You have four hours after you open the link.'))
        self.assertEqual(a['openingWindow'],240);self.assertFalse(a['deadline']);self.assertEqual(a['status'],'Needs review')
    def test_deadline_rollover_and_utc(self):
        a=extract_mail(msg('a','Assignment','Submit by Jan 2 at 10:00 UTC.'))
        self.assertEqual(a['deadline'],'2032-01-02T15:30+05:30')
    def test_real_wording_generalized(self):
        a=extract_mail(msg('x','Assessment','Complete the assessment within 4 hours of opening the assessment link. If not started, the assessment link will be valid for 7 days.'))
        self.assertEqual(a['openingWindow'],240);self.assertEqual(a['deadline'],'2032-01-05T08:00+05:30')
        b=extract_mail(msg('y','Project','It takes about 3 hours. Please send it on your page by Wednesday, 31 December at 11:59 pm India time.'))
        self.assertEqual(b['deadline'],'2031-12-31T23:59+05:30');self.assertEqual(b['minutes'],180)
        c=extract_mail(msg('z','Online Assessment','Complete no later than one week from now. Section 1 takes 100 minutes; section 2 typically takes 45 minutes; section 3 takes 6 minutes. Set aside at least 2.5 hours.'))
        self.assertEqual(c['deadline'],'2032-01-05T08:00+05:30');self.assertEqual(c['minutes'],151)
    def test_no_deadline_from_unrelated_date(self):
        self.assertEqual(extract_mail(msg('a','Assessment','Our company was founded Jan 5.'))['status'],'Needs review')
    def test_calendar_conflict_and_contiguous(self):
        s=default_state();s['messages']=[msg('a','SHL assessment','Invitation valid for seven days. Opening starts a four-hour completion window.')]
        s['events']=[dict(id='busy',title='Busy',start='2031-12-29T11:00:00+05:30',end='2031-12-29T12:00:00+05:30')]
        p=planner(s,BASE,days=2,work_start=9,work_end=19)
        blocks=p['blocks'];self.assertEqual([b['phase'] for b in blocks],['Preparation','Work','Submission buffer'])
        for b in blocks:self.assertFalse(overlap(parse_time(b['start']),parse_time(b['end']),parse_time(s['events'][0]['start']),parse_time(s['events'][0]['end'])))
        self.assertEqual((parse_time(blocks[1]['end'])-parse_time(blocks[1]['start'])).total_seconds(),14400)
        self.assertEqual(blocks[0]['end'],blocks[1]['start']);self.assertEqual(blocks[1]['end'],blocks[2]['start'])
    def test_no_slot_and_overdue(self):
        s=default_state();s['messages']=[msg('a','Assessment','Deadline Dec 29 at 10:00 IST. Four-hour assessment.')]
        p=planner(s,BASE,1,9,12);self.assertEqual(len(p['blocks']),0);self.assertEqual(len(p['unscheduled']),1)
    def test_newer_completion_same_thread_and_mismatched_job(self):
        s=default_state();s['messages']=[msg('a','Amazon assessment','Job ID 10517894. Deadline Jan 4 at 17:00 IST.',thread='same'),msg('b','Amazon assessment','Job ID 10488368. Your assessment was completed.',date='2031-12-29T10:00:00+05:30',thread='same')]
        p=planner(s,BASE);self.assertTrue(p['blocks'])
        s['messages'][1]['body']='Job ID 10517894. Your assessment was completed.'
        p=planner(s,BASE);self.assertFalse(p['blocks']);self.assertTrue(p['review'])
        s['messages'][1]['date']='2031-12-28T10:00:00+05:30'
        self.assertTrue(planner(s,BASE)['blocks'])
    def test_distinct_roles_same_thread(self):
        s=default_state();s['messages']=[msg('a','Assignment','Deadline Jan 2. You have been shortlisted for the Full Stack Internship.',thread='same'),msg('b','Assignment','Deadline Jan 2. You have been shortlisted for the AI Internship.',date='2031-12-29T08:01:00+05:30',thread='same')]
        p=planner(s,BASE);self.assertEqual(len({b['sourceId'] for b in p['blocks']}),2)
    def test_all_day_busy_and_transparent(self):
        s=default_state();s['messages']=[msg('a','Assignment','Due Dec 29 at 21:00 IST.')]
        s['events']=[dict(id='e',title='All-day',start='2031-12-29',end='2031-12-30',allDay=True)]
        self.assertFalse(planner(s,BASE,1)['blocks'])
        s['events'][0]['transparency']='transparent';self.assertTrue(planner(s,BASE,1)['blocks'])
    def test_fixed_conflict(self):
        s=default_state();m=msg('a','Interview','Appointment confirmed for Jan 2 at 8 PM IST.');m.update(event_start='2032-01-02T20:00:00+05:30',event_end='2032-01-02T21:00:00+05:30');s['messages']=[m]
        s['events']=[dict(id='busy',title='Other',start=m['event_start'],end=m['event_end'])]
        self.assertIn('Fixed appointment conflicts',planner(s,BASE)['unscheduled'][0]['reason'])
    def test_stale_and_partial_approval(self):
        s=default_state();s['messages']=[msg('a','Assessment','Deadline Jan 4 at 17:00 IST.'),msg('b','Assignment','Deadline Jan 3 at 17:00 IST.')]
        p=generate(s,start=BASE);self.assertFalse(s['events']);s['events'].append(dict(id='busy',title='Meeting',start='2031-12-30T10:00:00+05:30',end='2031-12-30T11:00:00+05:30'))
        with self.assertRaises(DomainError):approve(s,p['id'],['mail:a'])
        p=generate(s,start=BASE);approve(s,p['id'],['mail:a']);self.assertTrue(all(e.get('plannerSourceId')!='mail:b' for e in s['events']))
        self.assertFalse(any(b['sourceId']=='mail:a' for b in generate(s,start=BASE)['blocks']))
    def test_google_updates_and_cancellation(self):
        s=default_state();e=dict(title='Meeting',start=BASE,end='2031-12-29T10:00:00+05:30',externalId='calendar:1',googleEventId='one',calendarId='primary',source='Google Calendar')
        import_snapshot(s,{'events':[e]});e['start']='2031-12-29T09:00:00+05:30';import_snapshot(s,{'events':[e]});self.assertEqual(len(s['events']),1);self.assertEqual(s['events'][0]['start'],e['start'])
        import_snapshot(s,{'events':[dict(externalId='calendar:1',status='cancelled')]});self.assertEqual(s['events'][0]['status'],'cancelled')
    def test_mail_body_prefers_plain_and_ignores_attachments(self):
        enc=lambda v:base64.urlsafe_b64encode(v.encode()).decode()
        p=dict(parts=[dict(mimeType='text/html',body={'data':enc('<p>HTML</p>')}),dict(mimeType='text/plain',body={'data':enc('Deadline Jan 2')}),dict(mimeType='text/plain',filename='private.txt',body={'data':enc('secret')})])
        self.assertEqual(mail_body(p),'Deadline Jan 2')
    def test_api_full_flow(self):
        with tempfile.TemporaryDirectory() as t:
            c=TestClient(create_app(Path(t)/'db.sqlite3',background=False,calendar_writer=lambda e: {'id':'mock'}))
            c.post('/api/import',json={'messages':[{'subject':'Assessment','body':'Deadline Jan 4 at 17:00 IST. Four-hour assessment.','date':BASE,'externalId':'fixture'}]})
            p=c.post('/api/planner/generate',json={'start':BASE}).json();self.assertTrue(p['blocks'])
            self.assertEqual(c.get('/api/state').json()['events'],[])
            sid=p['blocks'][0]['sourceId']
            self.assertEqual(c.get('/api/planner/'+p['id']+'/ics').status_code,404)
            r=c.post('/api/planner/'+p['id']+'/approve',json={'sourceIds':[sid]});self.assertEqual(r.status_code,200,r.text)
            self.assertEqual(c.post('/api/planner/'+p['id']+'/approve',json={'sourceIds':[sid]}).status_code,400)
            self.assertIn('BEGIN:VALARM',c.get('/api/planner/'+p['id']+'/ics').text)
            event=c.get('/api/state').json()['events'][0]
            self.assertNotIn('publishStatus',event)
            self.assertEqual(c.post('/api/events/'+event['id']+'/publish').status_code,200)
            self.assertEqual(c.post('/api/events/'+event['id']+'/publish').status_code,400)
            c.close()
if __name__=='__main__':unittest.main()
