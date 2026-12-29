import hashlib, unittest
import fitz
from backend.resume import inspect_template,render,ResumeError
class ResumeTest(unittest.TestCase):
    def setUp(self):
        with fitz.open() as d:
            p=d.new_page();p.insert_text((60,60),'EXPERIENCE',fontname='hebo',fontsize=12)
            p.insert_text((60,90),'Built production applications using Python and SQL',fontsize=11)
            p.insert_text((60,120),'EDUCATION 2027',fontsize=11)
            self.data=d.tobytes()
        self.sha=hashlib.sha256(self.data).hexdigest()
    def test_preserve_original_and_render(self):
        info=inspect_template(self.data,'Python SQL developer')
        self.assertEqual(info['spans'][1]['match'],2)
        out=render(self.data,[{'index':1,'text':'Built SQL and Python applications'}],self.sha)
        with fitz.open(stream=out,filetype='pdf') as d:
            self.assertEqual(len(d),1);text=d[0].get_text();self.assertIn('EXPERIENCE',text)
            self.assertIn('EDUCATION 2027',text);self.assertIn('Built SQL and Python applications',text)
        self.assertEqual(hashlib.sha256(self.data).hexdigest(),self.sha)
    def test_reject_overflow_and_numbers(self):
        for edits in ([{'index':1,'text':'W'*300}],[{'index':2,'text':'EDUCATION 2026'}]):
            with self.assertRaises(ResumeError):render(self.data,edits,self.sha)
    def test_reject_stale(self):
        with self.assertRaises(ResumeError):render(self.data,[{'index':1,'text':'Python'}],'wrong')
