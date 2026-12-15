"""Local planning-only entry to the already pinned MSW PR63 router.
No external I/O, customer operations, logging of queries, or model requests.
Only explicit local CLI routing intent is intercepted. Other turns are untouched.
"""
from __future__ import annotations
import hashlib, json, os, re, shutil, stat, subprocess
from pathlib import Path

NAME='msw-router-pr63-entry'
RELEASE='msw-skills-router-pl-pr63'
VERSION='36b03cf1fa0602d44519464ca7f32503f78edf0b6386195ccf2bab01dd4a0527'
PINS={'skill-match-pr63.mjs':'74025a982518cd317af3e5768c75cedc101ecef6c548c6fcdd2b8d359b6590e1',
      'route-pr63.mjs':'e23ef3abb0ad5798be64e25a2d6458c5fd866b5908ba257d5ab964026a447f8a',
      'catalog.json':'080d1c857c8704de5605a014efd5c57a5401e16872e469fcdd1322716c4ca0e6'}
_PREFIX=re.compile(r'^\s*(?:MSW\s+(?:ROUTER|ZADANIE\s+DO\s+ROUTINGU)\s*[:\-]|(?:dobierz|znajdź|znajdz|wskaż|wskaz)\s+(?:instrukcję|instrukcje|procedurę|procedure)\s+(?:do|dla)\s+(?:zadania\s*)?[:\-]?)\s*(.*)\Z',re.I|re.S)
_SENSITIVE=re.compile(r'@|https?://|\b(?:\d[\s().+-]*){7,}\d\b|\b\d{2}-\d{3}\b|\b(?:pesel|nip|iban|hasło|haslo|password|token|api.?key|numer telefonu|adres klienta)\b',re.I)


def _read_pin(path, expected):
    if path.resolve()!=path: raise ValueError('path')
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,'rb') as f:
        s=os.fstat(f.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or s.st_uid!=os.geteuid() or s.st_mode&0o077 or s.st_size>500000:raise ValueError('file')
        raw=f.read(500001)
    if hashlib.sha256(raw).hexdigest()!=expected:raise ValueError('pin')


def _route(query, home):
    root=Path(home).resolve()/'skills'/RELEASE
    if root.resolve()!=root:raise ValueError('root')
    for name,pin in PINS.items():_read_pin(root/name,pin)
    exe=shutil.which('node')
    if not exe:raise ValueError('node')
    exe=Path(exe).resolve();s=exe.stat()
    if not stat.S_ISREG(s.st_mode) or s.st_uid not in (0,os.geteuid()) or s.st_mode&0o022:raise ValueError('node')
    result=subprocess.run([str(exe),str(root/'route-pr63.mjs')],input=json.dumps({'query':query,'limit':1},ensure_ascii=False).encode(),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=15,cwd=root,env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','HOME':str(root)})
    out=json.loads(result.stdout)
    if result.returncode or out.get('catalogVersion')!=VERSION or out.get('actionsExecuted') is not False or out.get('externalCalls')!=0 or out.get('costUsd')!=0 or out.get('needsReview') is not True:raise ValueError('response')
    return out


def _message(status, ids=(), industry=None, intent=None):
    # Only bounded, validated identifiers and enum-like classifications are returned.
    data={'router':'PR63','status':status,'candidateIds':list(ids),'reviewRequired':True,'actionsExecuted':False,'modelCalls':0,'costUsd':0}
    if industry is not None:data['industry']=industry
    if intent is not None:data['intent']=intent
    return {'action':'block','message':'MSW ROUTER — wyłącznie lokalny wybór kandydatów; żadna instrukcja nie została uruchomiona. '+json.dumps(data,ensure_ascii=False,sort_keys=True)}


def route_hook(*,user_message=None,platform='',parent_session_id='',**_):
    # Do not intercept Telegram, WhatsApp, API, subagents or other customer channels.
    # Permissions are not derived from text. The local CLI is the sole supported entry.
    if platform!='cli' or parent_session_id or not isinstance(user_message,str):return None
    if len(user_message)>4000:
        # Only explicit short prefix matching should be considered; ordinary long turns are untouched.
        if not _PREFIX.match(user_message[:100]):return None
        return _message('INVALID_INPUT')
    match=_PREFIX.fullmatch(user_message)
    if not match:return None
    query=match.group(1).strip()
    if not 2<=len(query)<=3000:return _message('INVALID_INPUT')
    if _SENSITIVE.search(query):return _message('PRIVATE_INPUT_REFUSED')
    try:
        from hermes_constants import get_hermes_home
        r=_route(query,get_hermes_home())
        status=r.get('status')
        if status not in ('CANDIDATES_ONLY','NO_MATCH','NO_TERMS','INVALID_INPUT'):raise ValueError('status')
        rows=r.get('matches')
        if not isinstance(rows,list) or len(rows)>1:raise ValueError('matches')
        ids=[]
        for row in rows:
            rid=row.get('id')
            if not isinstance(rid,str) or not re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,127}',rid) or row.get('pinned') is not True or row.get('reviewRequired') is not True or row.get('actionsExecuted') is not False:raise ValueError('candidate')
            ids.append(rid)
        if (status=='CANDIDATES_ONLY')!=bool(ids):raise ValueError('candidate_state')
        industry,intent=r.get('industry'),r.get('intent')
        if not all(isinstance(v,str) and re.fullmatch(r'[a-z][a-z0-9-]{0,63}',v) for v in (industry,intent)):raise ValueError('classification')
        return _message(status,ids,industry,intent)
    except Exception:
        return _message('HOLD')


def register(ctx):
    ctx.register_hook('pre_llm_call',route_hook)
