"""Local planning-only entry to the already pinned MSW PR63 router.
No external I/O, customer operations, logging of queries, or model requests.
Local CLI routing: explicit planning or high-confidence native text candidate only.
"""
from __future__ import annotations
import hashlib, json, os, re, shutil, stat, subprocess, unicodedata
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


def _route_original(query, home):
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


# The 12 installed, reviewed text procedures; only metadata and body hashes.
LOCAL_GROUP='msw-procedury-pl-20261215'
LOCAL_VERSION='msw-pl-2026-12-15-v1'
LOCAL_PINS={
  "msw-kosztorys-przyjecie": [
    "Przyjęcie kosztorysu i danych do wyceny",
    "ff45622fe061c99d8f1a867cd41ba3c1b5bcb63cc15f7ba0ef3369e17f02eb7d"
  ],
  "msw-kosztorys-kontrola-zakresu": [
    "Kontrola kosztorysu naprawy i zakresu prac",
    "509f45f928aac99d9dc9720aa7f240c65bc2ad77ccc819153e8ea123a4c613eb"
  ],
  "msw-kosztorys-arytmetyka": [
    "Kontrola ilości, stawek, sum i podatku",
    "401b681ad556abeebefd9ede594301278d804f3e9f1789a088705de0a50abfa4"
  ],
  "msw-kosztorys-wycena-szkic": [
    "Sporządzanie wstępnej wyceny naprawy",
    "7992f4073554a50975ba48c0059cb4c25e5c28d7c780438ab81afef3ebb62614"
  ],
  "msw-kosztorys-naprawa-wymiana": [
    "Porównanie naprawy z wymianą",
    "d6ace34ac663ce039a0c1caa3a3bab962cf676e07e211223119333f437a6dfa1"
  ],
  "msw-kosztorys-zmiana-zakresu": [
    "Wycena prac dodatkowych i zmiana zakresu",
    "4f418cbb7b2cad9b6d308bb9306a010c97e13e8b6f9944fc1f044dc43fd8dd3c"
  ],
  "msw-spawanie-wywiad": [
    "Wywiad i dane do wyceny usług spawalniczych",
    "0835d34c2c5a488141b69842e63e7bc6f66fcdca3e72b0f6dc57c56f4b8c7f9b"
  ],
  "msw-spawanie-wycena-ogolna": [
    "Kalkulacja wyceny mobilnego spawacza",
    "b79999164efd768f724ce255af6e5e7c4d1e028c31f12c7d8aa9fa540416624f"
  ],
  "msw-spawanie-brama-furtka": [
    "Wycena spawania i naprawy bramy lub furtki",
    "7f35714ac2d7ba994a96dbea7979c6b6aa1a5538239fb266e7473abf04a4ba5a"
  ],
  "msw-spawanie-konstrukcja": [
    "Wycena spawania ram, balustrad i konstrukcji",
    "e583d2902ff51f987b3fd8642c2afdcd7894095e8d7ad79a2a7b82a5ff1d3e48"
  ],
  "msw-spawanie-bezpieczenstwo": [
    "Kwalifikacja bezpieczeństwa i ograniczenia zlecenia spawalniczego",
    "a3d98085f2a58568e32c0d7e3d4264723ef8e18e1386d852a5506d77b7dd8675"
  ],
  "msw-spawanie-odbior-rozliczenie": [
    "Odbiór i rozliczenie robót spawalniczych",
    "8823806eff13211be4d4d0f2e275c50b1bc4ec7555ce09764edb57247517cf8d"
  ]
}
def _fold(text):
    return re.sub(r'[^a-z0-9]+',' ',''.join(c for c in unicodedata.normalize('NFD',text.lower().replace('ł','l')) if not unicodedata.combining(c))).strip()

def _local_pick(query, result):
    if result.get('status') not in ('NO_MATCH','CANDIDATES_ONLY'):return None
    intent,industry=result.get('intent'),result.get('industry')
    explicit=re.fullmatch(r'\s*skill\s*:\s*([a-z0-9-]+)\s*',query,re.I)
    if explicit:return explicit.group(1).lower() if explicit.group(1).lower() in LOCAL_PINS else None
    if intent in ('ambiguous','unsupported','explicit-id'):return None
    q=_fold(query)
    # Refuse negated, operational or mixed requests rather than guessing.
    if re.search(r'\b(?:nie|bez|wyslij|wysyl\w*|zadzwon|zaplac|przelew\w*|zatwierdz\w*|zlec|zlecaj|uruchom|usun)\b',q):return None
    h=lambda expr: re.search(r'\b(?:'+expr+r')\b',q) is not None
    if intent=='welding' and industry=='welding':
        if h(r'odbior\w*|rozlicz\w*|protokol\w*'):return 'msw-spawanie-odbior-rozliczenie'
        if h(r'bezpieczenstw\w*|zagrozen\w*|pozar\w*|zbiornik\w*|bhp'):return 'msw-spawanie-bezpieczenstwo'
        if h(r'wywiad\w*|kompletnosc\w*|ogledzin\w*|brakujac\w*'):return 'msw-spawanie-wywiad'
        if h(r'kosztorys\w*|wycen\w*|kalkulac\w*|cen\w*|ofert\w*|koszt\w*|zakres\w*'):
            if h(r'bram\w*|furtk\w*|zawias\w*'):return 'msw-spawanie-brama-furtka'
            if h(r'konstrukcj\w*|balustrad\w*|ram\w*'):return 'msw-spawanie-konstrukcja'
            return 'msw-spawanie-wycena-ogolna'
    if isinstance(intent,str) and intent.startswith('estimate-'):
        if h(r'zmian\w*|dodatkow\w*|aneks\w*|doplat\w*'):return 'msw-kosztorys-zmiana-zakresu'
        if h(r'wymian\w*|regenerac\w*|wariant\w*|alternatyw\w*') and h(r'porown\w*|wariant\w*|alternatyw\w*'):return 'msw-kosztorys-naprawa-wymiana'
        if h(r'netto|brutto|vat|sum\w*|rabat\w*|marz\w*|arytmetyk\w*|przelicz\w*'):return 'msw-kosztorys-arytmetyka'
        if h(r'przyjm\w*|przyjec\w*|kompletnosc\w*|brakujac\w*'):return 'msw-kosztorys-przyjecie'
        if intent=='estimate-review':return 'msw-kosztorys-kontrola-zakresu'
        if intent in ('estimate-create','estimate-general','estimate-email'):return 'msw-kosztorys-wycena-szkic'
    return None

def _local_candidate(name,home):
    title,pin=LOCAL_PINS[name]
    path=Path(home).resolve()/'skills'/LOCAL_GROUP/name/'SKILL.md'
    # File pin covers both the exact reviewed body and the generated native metadata.
    expected_header=('---\nname: '+name+'\ndescription: '+json.dumps(title+'. Polska procedura MSW; wyłącznie analiza i szkic do weryfikacji.',ensure_ascii=False)+'\n---\n\n').encode()
    if path.resolve()!=path:raise ValueError('local path')
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW),'rb') as f:
        s=os.fstat(f.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or s.st_mode&0o077 or s.st_uid!=os.geteuid() or s.st_size>20000:raise ValueError('local file')
        raw=f.read(20001)
    if not raw.startswith(expected_header) or hashlib.sha256(raw[len(expected_header):]).hexdigest()!=pin:raise ValueError('local pin')
    # Re-check the active native catalog so a later operator disable or name conflict is honored.
    from tools.skills_tool import _skill_catalog
    found=[r for r in _skill_catalog(skip_disabled=False,include_hidden=False) if r.get('load_name')==name]
    if len(found)!=1 or Path(found[0]['path'])!=path:raise ValueError('local unavailable')
    return {'id':name,'title':title,'repo':'MSW','sha':pin,'path':str(path.relative_to(Path(home).resolve())),'license':'Procedura własna MSW','pinned':True,'score':100,'reviewRequired':True,'actionsExecuted':False,'sourceKind':'MSW_LOCAL','sourceVersion':LOCAL_VERSION}

def _route(query,home):
    result=_route_original(query,home)
    name=_local_pick(query,result)
    if not name:return result
    candidate=_local_candidate(name,home)
    return {**result,'status':'CANDIDATES_ONLY','matched':True,'matches':[candidate],'fallbackHint':None,'localVersion':LOCAL_VERSION}


def _message(status, ids=(), industry=None, intent=None):
    # Only bounded, validated identifiers and enum-like classifications are returned.
    data={'router':'PR63+MSW12','status':status,'candidateIds':list(ids),'reviewRequired':True,'actionsExecuted':False,'modelCalls':0,'costUsd':0}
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
    # Ordinary CLI tasks only opt into the new text-skill selector for relevant terms.
    # No automatic execution or customer-channel change.
    automatic=match is None
    query=match.group(1).strip() if match else user_message.strip()
    if automatic and not re.search(r'\b(?:kosztorys\w*|wycen\w*|spaw\w*|zespaw\w*|pospaw\w*)\b',_fold(query)):return None
    if not 2<=len(query)<=3000:return None if automatic else _message('INVALID_INPUT')
    if _SENSITIVE.search(query):return None if automatic else _message('PRIVATE_INPUT_REFUSED')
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
        if automatic and (not ids or ids[0] not in LOCAL_PINS):return None
        industry,intent=r.get('industry'),r.get('intent')
        if not all(isinstance(v,str) and re.fullmatch(r'[a-z][a-z0-9-]{0,63}',v) for v in (industry,intent)):raise ValueError('classification')
        return _message(status,ids,industry,intent)
    except Exception:
        return _message('HOLD')


def register(ctx):
    ctx.register_hook('pre_llm_call',route_hook)
