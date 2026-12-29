"""Fail CI if sensitive runtime data or personal documents are tracked."""
import subprocess
from pathlib import PurePosixPath
files=subprocess.check_output(['git','ls-files','-z']).decode().split('\0')
bad=[]
for f in filter(None,files):
    p=PurePosixPath(f);n=p.name.lower()
    if any(x in p.parts for x in ('data','.migration-private','.venv','.vercel','documents')) or n.endswith(('.sqlite3','.sqlite3-wal','.sqlite3-shm','.pdf','.docx','.zip','.ics','.jks','.keystore','.p12','.pfx')) or (n.startswith('.env') and n!='.env.example') or n in ('credentials.json','token.json','workspace.json') or n.endswith('_token.json') or n.startswith('snapshot'):
        bad.append(f)
if bad:raise SystemExit('Private runtime files are tracked: '+', '.join(bad))
print('Tracked source privacy check passed')
