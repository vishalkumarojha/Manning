import unittest, datetime as dt
from backend.discovery import build, due
from backend.store import default_state
from backend.domain import add_job
class DiscoveryTests(unittest.TestCase):
    def test_daily_and_filtering(self):
        s=default_state();s['discovery_enabled']=True
        at=dt.datetime(2026,12,29,4,30,tzinfo=dt.timezone.utc)
        self.assertTrue(due(s,at));self.assertFalse(due(s,at-dt.timedelta(minutes=1)))
        for company,status in [('A','Discovered'),('B','Applied')]:
            j,_=add_job(s,dict(title='Frontend Intern',company=company,description='React JavaScript Python',location='Bengaluru',url='https://example.com/'+company,source='Indeed'))
            j['status']=status
        result=build(s,at=at)
        self.assertEqual(result['total_matches'],1)
        self.assertEqual(result['coverage'][0]['imported_records'],2)
        self.assertFalse(result['coverage'][0]['live_search'])
        self.assertFalse(due(s,at))
