import json, sqlite3, threading, uuid
from datetime import datetime, timezone
from pathlib import Path
def now(): return datetime.now(timezone.utc).isoformat()
def uid(): return uuid.uuid4().hex
def default_state():
    return dict(profile=dict(name='',skills='React, JavaScript, Python, FastAPI, SQL, Git',roles='Software Engineer, Frontend, Backend, Full Stack, AI, Machine Learning',locations='India, Remote, Bengaluru, Gurgaon',graduation='2027',stipend=35000,target=10),jobs=[],messages=[],tasks=[],events=[],sources=[],docs=[],activity=[],approvals=[],chats=[],memories=[],last_scan=None)
class Store:
    def __init__(self,path):
        self.path=str(path);Path(self.path).parent.mkdir(parents=True,exist_ok=True)
        self.lock=threading.RLock()
        with self.connect() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("CREATE TABLE IF NOT EXISTS workspace(id INTEGER PRIMARY KEY CHECK(id=1), value TEXT NOT NULL)")
            c.execute("INSERT OR IGNORE INTO workspace VALUES(1,?)",(json.dumps(default_state()),))
    def connect(self):
        c=sqlite3.connect(self.path,timeout=15);c.row_factory=sqlite3.Row;return c
    def read(self):
        with self.lock,self.connect() as c:return json.loads(c.execute('SELECT value FROM workspace WHERE id=1').fetchone()[0])
    def mutate(self,fn):
        with self.lock,self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            s=json.loads(c.execute('SELECT value FROM workspace WHERE id=1').fetchone()[0]);result=fn(s)
            c.execute('UPDATE workspace SET value=? WHERE id=1',(json.dumps(s,ensure_ascii=False),));return result
def log(s,message):
    s['activity'].insert(0,dict(id=uid(),message=message,date=now()));s['activity']=s['activity'][:500]
