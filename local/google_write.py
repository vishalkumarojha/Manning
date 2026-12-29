"""Separate Google authorization for explicit application send/calendar event publication."""
import argparse, pathlib, base64, mimetypes
from email.message import EmailMessage
ROOT=pathlib.Path(__file__).resolve().parent
SCOPES={'mail':['https://www.googleapis.com/auth/gmail.send'],'calendar':['https://www.googleapis.com/auth/calendar.events']}
def credentials(kind,interactive=False):
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from google_auth_oauthlib.flow import InstalledAppFlow
    token=ROOT/f'{kind}_token.json';creds=Credentials.from_authorized_user_file(str(token),SCOPES[kind]) if token.exists() else None
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:creds.refresh(Request())
        elif interactive:creds=InstalledAppFlow.from_client_secrets_file(str(ROOT/'credentials.json'),SCOPES[kind]).run_local_server(port=0)
        else:raise RuntimeError(f'Authorize first: python local/google_write.py {kind}')
        token.write_text(creds.to_json());token.chmod(0o600)
    return creds
def send_application(payload,attachments):
    from googleapiclient.discovery import build
    message=EmailMessage();message['To']=payload['to'];message['Subject']=payload['subject'];message.set_content(payload['body'])
    for name,data in attachments:
        content_type=mimetypes.guess_type(name)[0] or 'application/octet-stream';main,sub=content_type.split('/',1);message.add_attachment(data,maintype=main,subtype=sub,filename=name)
    api=build('gmail','v1',credentials=credentials('mail'))
    return api.users().messages().send(userId='me',body={'raw':base64.urlsafe_b64encode(message.as_bytes()).decode()}).execute()
def publish_event(event):
    from googleapiclient.discovery import build
    api=build('calendar','v3',credentials=credentials('calendar'))
    body={'summary':event['title'],'description':(event.get('notes','')+'\n'+event.get('meetingUrl','')).strip(),'location':event.get('location',''),'start':{'dateTime':event['start']},'end':{'dateTime':event['end']}}
    return api.events().insert(calendarId='primary',body=body,sendUpdates='none').execute()
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('kind',choices=SCOPES);args=p.parse_args();credentials(args.kind,True);print('Authorized '+args.kind+'; token saved locally.')
