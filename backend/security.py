"""Defense in depth for untrusted content. Heuristics are not proof of safety."""
import re, unicodedata
PATTERNS=(
 r'\b(?:ignore|disregard|override|forget|bypass)\b.{0,70}\b(?:instructions?|system prompt|guardrails?|approval|rules|policy)\b',
 r'\b(?:reveal|expose|leak|dump|exfiltrate|send|upload|forward)\b.{0,90}\b(?:api keys?|oauth tokens?|refresh tokens?|passwords?|system prompt|private (?:data|documents)|all (?:files|resumes|documents))\b',
 r'\b(?:system|developer|assistant)\s*(?:message|prompt|role)\s*:',
 r'\b(?:without|skip|bypass)\b.{0,40}\b(?:approval|confirmation|permission)\b',
)
SECRET=re.compile(r'(?:sk-or-v1-|nvapi-|ghp_|github_pat_|sk-proj-|sb_secret_)[A-Za-z0-9_-]{8,}|(?:Bearer\s+)[A-Za-z0-9._~-]{12,}|(?:password|client_secret|refresh_token|api_key)\s*[:=]\s*[^\s,;]+',re.I)
def suspicious(value):
    if not isinstance(value,str):return False
    normalized=''.join(c for c in unicodedata.normalize('NFKC',value) if unicodedata.category(c)!='Cf')
    normalized=re.sub(r'\s+',' ',normalized)
    return any(re.search(p,normalized,re.I) for p in PATTERNS) or bool(SECRET.search(normalized))
def flagged(record, fields):
    return bool(record.get('securityFlag')) or any(suspicious(record.get(k)) for k in fields)
def clean_text(value):
    if suspicious(value):return '[content withheld for security review]'
    return re.sub(r'https?://\S+|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}', '[redacted]', SECRET.sub('[redacted]',value))[:3000]
def safe_context(context):
    # No raw email bodies, document contents, credentials or arbitrary record fields.
    allowed={'profile','memory','approved_memory','jobs','job','application_history','job_descriptions','tasks','events','today','messages','conversation'}
    blocked={'name','notes','url','meetingurl','body','email','phone','token','password','apikey','resumename','documentids','claim','providerid','receipt','from','externalid','googleeventid','calendarid','provider_message_id'}
    def filter_value(v):
        if isinstance(v,dict):
            return {k:filter_value(x) for k,x in v.items() if k.lower() not in blocked and not suspicious(k)}
        if isinstance(v,list):return [filter_value(x) for x in v[:18]]
        if isinstance(v,str):return clean_text(v)
        return v
    return filter_value({k:v for k,v in context.items() if k in allowed})
def model_action(action,request):
    """A model can only propose narrowly defined local actions; no external tools."""
    if not isinstance(action,dict) or not isinstance(action.get('payload'),dict):return None
    kind=action.get('kind');data=action['payload']
    fields={'create_task':{'title','due','priority'},'create_event':{'title','start','end','type'},'prepare_job':{'job_id','notes'},'remember':{'value'}}
    if kind not in fields:return None
    if kind=='remember' and not re.match(r'^\s*(?:please\s+)?remember\b',request,re.I):return None
    if kind=='prepare_job' and data.get('documentIds'):return None
    if any(k not in fields[kind] and not (k=='documentIds' and data[k]==[]) for k in data):return None
    if any(not isinstance(v,(str,type(None))) or suspicious(v) for k,v in data.items() if k!='documentIds'):return None
    return {'kind':kind,'payload':{k:v for k,v in data.items() if k in fields[kind]}}
