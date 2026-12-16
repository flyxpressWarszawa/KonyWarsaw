#!/usr/bin/env python3
"""Install exactly one local-only planning ingress plugin before Hermes starts.
Extend the existing local router atomically; preserve customer channels, permissions, config and business policy.
"""
from __future__ import annotations
import fcntl, hashlib, json, os, re, stat, subprocess, sys, tempfile
from pathlib import Path
SERVICE='srv-dbltdb9srm7s73ec0v00'
BASE=Path('/var/data/msw-hermes');HOME=BASE/'home';PY=BASE/'envs/v0.23.0-2bd378ed1b8d/bin/python'
STATE=BASE/'msw-pr63-native-entry-20261215';NAME='msw-router-pr63-entry';RELEASE='msw-skills-router-pl-pr63'
OLD_INIT='95a087299916907db7c38101482d0920e11fd2c7a9ace2612e9b1acfaf0d8481'
PINS={'__init__.py':'fd73d3cb0c3136dcb63ea348de713cae03f80ee2c955bb97eed353295c0feef2','plugin.yaml':'248aeeca18d062c0caa32e978e7b2c480392c44fdefb10f1ef093d777b0efbae'}
ROUTER_PINS={'skill-match-pr63.mjs':'74025a982518cd317af3e5768c75cedc101ecef6c548c6fcdd2b8d359b6590e1','route-pr63.mjs':'e23ef3abb0ad5798be64e25a2d6458c5fd866b5908ba257d5ab964026a447f8a','catalog.json':'080d1c857c8704de5605a014efd5c57a5401e16872e469fcdd1322716c4ca0e6'}

def req(ok,code):
    if not ok:raise ValueError(code)
def sha(raw):return hashlib.sha256(raw).hexdigest()
def realdir(p):return p.is_dir() and p.resolve()==p and p.stat().st_uid==os.geteuid()
def read(p,private=False):
    req(p.resolve()==p,'PATH');fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,'rb') as f:
        s=os.fstat(f.fileno());req(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and s.st_uid in (0,os.geteuid()) and s.st_size<=1000000,'FILE')
        if private:req(s.st_uid==os.geteuid() and s.st_mode&0o077==0,'PRIVATE_MODE')
        return f.read(1000001)
def write(p,b):
    with os.fdopen(os.open(p,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600),'wb') as f:f.write(b);f.flush();os.fsync(f.fileno())
    req(read(p,True)==b,'READBACK')
def pinned(root,pins,private=False):
    req(realdir(root) or (root.is_dir() and root.resolve()==root),'SOURCE_DIR')
    files={n:read(root/n,private) for n in pins};req(all(sha(files[n])==h for n,h in pins.items()),'SOURCE_PIN');return files

def identity(client):
    status=client.call('status')
    req(isinstance(status,dict) and status.get('status')=='CONNECTED' and status.get('agentId')=='hermes-render-central' and status.get('paused') is False,'REGISTRY_IDENTITY')

def registry_client():
    client_dir=BASE/'msw-ai-registry';req(realdir(client_dir),'REGISTRY_DIR')
    src=client_dir/'hermes_panel_client.py'
    req(src.is_file() and src.resolve()==src and src.stat().st_uid==os.geteuid(),'REGISTRY_CLIENT')
    if str(client_dir) not in sys.path:sys.path.append(str(client_dir))
    from hermes_panel_client import Client
    return Client()

def _yaml_codec():
    # Hermes has a pinned YAML 1.1 parser; PyYAML is only the local test fallback.
    try:
        from hermes_yaml import safe_load, roundtrip_yaml
        return safe_load, lambda text:roundtrip_yaml().compose(text)
    except ModuleNotFoundError:
        if os.getenv('RENDER_SERVICE_ID')==SERVICE:raise
        import yaml
        return yaml.safe_load,yaml.compose

def append_enabled(raw):
    """Preserve bytes/comments; add exactly one sequence line; reject unfamiliar layouts."""
    safe_load,compose=_yaml_codec();text=raw.decode('utf-8');cfg=safe_load(text);node=compose(text)
    req(isinstance(cfg,dict) and isinstance(cfg.get('plugins'),dict),'CONFIG_SHAPE')
    p=cfg['plugins'];enabled=p.get('enabled');disabled=p.get('disabled',[]);entries=p.get('entries',{})
    req(isinstance(enabled,list) and enabled and all(isinstance(z,str) for z in enabled) and len(set(enabled))==len(enabled),'ENABLED_SHAPE')
    req(isinstance(disabled,list) and NAME not in disabled and isinstance(entries,dict),'DISABLED')
    req(not isinstance(entries.get(NAME),dict) or entries[NAME].get('enabled') is not False,'EXPLICIT_DISABLED')
    if NAME in enabled:return raw,False
    def mapping(n,key):
        req(getattr(n,'id',None)=='mapping','MAPPING');matches=[v for k,v in n.value if k.value==key];req(len(matches)==1,'KEY');return matches[0]
    seq=mapping(mapping(node,'plugins'),'enabled');req(getattr(seq,'id',None)=='sequence' and not seq.flow_style and seq.value,'LAYOUT')
    last=seq.value[-1];req(getattr(last,'id',None)=='scalar' and last.start_mark.line==last.end_mark.line,'LAYOUT')
    lines=text.splitlines(keepends=True);idx=last.start_mark.line;line=lines[idx];prefix=re.match(r'^(\s*)-\s+',line);req(prefix is not None and line.endswith('\n'),'LAYOUT')
    nl='\r\n' if line.endswith('\r\n') else '\n';indent=prefix.group(1);req('\n' not in indent and '\r' not in indent,'LAYOUT')
    lines.insert(idx+1,indent+'- '+NAME+nl);new=''.join(lines).encode();expected=safe_load(text);expected['plugins']['enabled'].append(NAME)
    req(safe_load(new)==expected,'CONFIG_SEMANTIC');return new,True

TRIAL=r'''
import importlib.util,json,sys
from pathlib import Path
from types import SimpleNamespace
from hermes_constants import get_hermes_home
from tools.skills_tool import _skill_catalog,skill_view
mode=sys.argv[1]
home=Path(get_hermes_home())
name='msw-router-pr63-entry'
if mode=='isolated':
    from hermes_cli.plugins import get_plugin_manager
    from agent.turn_context import _collect_pre_llm_call_context
    m=get_plugin_manager();m.discover_and_load()
    found=[p for p in m.list_plugins() if p.get('name')==name]
    if len(found)!=1 or not found[0].get('enabled') or found[0].get('error') or found[0].get('version')!='1.0.0':raise SystemExit(4)
else:
    # Production file and profile; do not load unrelated enabled plugins.
    spec=importlib.util.spec_from_file_location('msw_native_router12_readback',home/'plugins'/name/'__init__.py')
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
def run(text,platform='cli',parent=''):
    if mode=='isolated':
        a=SimpleNamespace(session_id='msw-pr63-entry-synthetic',model='synthetic-no-provider',platform=platform,_parent_session_id=parent,_user_id='',_persist_disabled=False)
        blocks=[];ctx=_collect_pre_llm_call_context(a,effective_task_id='synthetic',turn_id='synthetic',original_user_message=text,messages=[],conversation_history=[],blocks=blocks)
        if ctx:raise SystemExit(5)
        if not blocks:return None
        if len(blocks)!=1:raise SystemExit(6)
        msg=blocks[0]
    else:
        response=mod.route_hook(user_message=text,platform=platform,parent_session_id=parent)
        if not response:return None
        if response.get('action')!='block':raise SystemExit(6)
        msg=response.get('message','')
    if not msg.startswith('MSW ROUTER —'):raise SystemExit(6)
    return json.loads(msg[msg.index('{'):])
valid=[('Dobierz instrukcję dla zadania: Napraw formularz ze zdjęciami i walidacją błędów.','CANDIDATES_ONLY','form-handling'),('MSW ROUTER: Zaplanuj pozycjonowanie lokalne strony serwisu technicznego w Warszawie.','CANDIDATES_ONLY','programmatic-seo'),('MSW ROUTER: Zweryfikuj otrzymaną wycenę naprawy jacuzzi.','CANDIDATES_ONLY','msw-kosztorys-kontrola-zakresu'),('MSW ROUTER: Zdiagnozuj awarię samochodu i jacuzzi.','NO_MATCH',None),('MSW ROUTER: Wyślij SMS do klienta.','NO_MATCH',None),('MSW ROUTER: test@example.invalid, napraw formularz','PRIVATE_INPUT_REFUSED',None),('MSW ROUTER:','INVALID_INPUT',None)]
new_cases=[["Przyjmij kosztorys i sprawdź kompletność danych do wyceny","msw-kosztorys-przyjecie"],["Klient przysłał kosztorys, sprawdź zakres naprawy","msw-kosztorys-kontrola-zakresu"],["Sprawdź sumy netto i brutto w kosztorysie","msw-kosztorys-arytmetyka"],["Przygotuj wstępną wycenę naprawy","msw-kosztorys-wycena-szkic"],["Porównaj wycenę naprawy z wariantem wymiany","msw-kosztorys-naprawa-wymiana"],["Wycena prac dodatkowych, zmiana zakresu kosztorysu","msw-kosztorys-zmiana-zakresu"],["Przygotuj wywiad i dane do wyceny spawania","msw-spawanie-wywiad"],["Kalkulacja wyceny mobilnego spawacza","msw-spawanie-wycena-ogolna"],["Mobilny spawacz wycena naprawy bramy","msw-spawanie-brama-furtka"],["Wycena spawania balustrady i konstrukcji","msw-spawanie-konstrukcja"],["Oceń bezpieczeństwo i zagrożenia spawania","msw-spawanie-bezpieczenstwo"],["Odbiór i rozliczenie robót spawalniczych","msw-spawanie-odbior-rozliczenie"]]
for q,n in new_cases:
    valid.append((q,'CANDIDATES_ONLY',n))
    valid.append(('MSW ROUTER: skill: '+n,'CANDIDATES_ONLY',n))
    # View native file through Hermes's actual skill tool, with no preprocessing.
    v=json.loads(skill_view(n,preprocess=False))
    if v.get('success') is not True or v.get('name')!=n or v.get('linked_files'):raise SystemExit(13)
for idx,(q,expected,candidate) in enumerate(valid):
    x=run(q)
    if not x or x['status']!=expected or x['candidateIds']!=([candidate] if candidate else []) or x['actionsExecuted'] or x['modelCalls'] or x['costUsd'] or not x['reviewRequired']:raise SystemExit(20+idx)
ignored=[('Napraw formularz','cli',''),('MSW ROUTER: Napraw formularz','telegram',''),('MSW ROUTER: Napraw formularz','api_server',''),('MSW ROUTER: Napraw formularz','cli','parent'),('Mobilny spawacz wycena naprawy bramy','telegram',''),('Wyślij SMS z wyceną spawania','cli',''),('Wycena spawania test@example.invalid','cli',''),('Zdiagnozuj awarię samochodu i sprawdź kosztorys jacuzzi','cli','')]
for q,platform,parent in ignored:
    if run(q,platform,parent) is not None:raise SystemExit(8)
print('MSW_PR63_ENTRY_TRIAL '+json.dumps({'nativeHook':True,'nativePlugin':True,'hookCases':len(valid)+len(ignored),'semanticLocal':len(new_cases),'explicitLocal':len(new_cases),'skillViews':len(new_cases),'modelCalls':0,'externalActions':False,'mode':mode},sort_keys=True))
'''

LOCAL_GROUP='msw-procedury-pl-20261215'
LOCAL_NAMES=["msw-kosztorys-przyjecie","msw-kosztorys-kontrola-zakresu","msw-kosztorys-arytmetyka","msw-kosztorys-wycena-szkic","msw-kosztorys-naprawa-wymiana","msw-kosztorys-zmiana-zakresu","msw-spawanie-wywiad","msw-spawanie-wycena-ogolna","msw-spawanie-brama-furtka","msw-spawanie-konstrukcja","msw-spawanie-bezpieczenstwo","msw-spawanie-odbior-rozliczenie"]

def probe(home,mode):
    env={'HOME':str(home),'HERMES_HOME':str(home),'PATH':str(PY.parent)+':'+os.environ.get('PATH','/usr/local/bin:/usr/bin:/bin'),'LANG':'C.UTF-8','HERMES_ENABLE_PROJECT_PLUGINS':'0','PYTHONDONTWRITEBYTECODE':'1','NO_COLOR':'1'}
    proc=subprocess.run([str(PY),'-I','-B','-c',TRIAL,mode],cwd=home,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=85)
    prefix=b'MSW_PR63_ENTRY_TRIAL ';req(proc.returncode==0 and prefix in proc.stdout,'NATIVE_TRIAL_'+str(proc.returncode))
    out=json.loads(proc.stdout.rsplit(prefix,1)[1].splitlines()[0]);req(out=={'nativeHook':True,'nativePlugin':True,'hookCases':39,'semanticLocal':12,'explicitLocal':12,'skillViews':12,'modelCalls':0,'externalActions':False,'mode':mode},'NATIVE_TRIAL_RESULT');return out

def trial(files,catalog):
    with tempfile.TemporaryDirectory(dir=STATE,prefix='trial-') as td:
        home=Path(td);p=home/'plugins'/NAME;p.mkdir(parents=True,mode=0o700);r=home/'skills'/RELEASE;r.mkdir(parents=True,mode=0o700)
        for n,b in files.items():write(p/n,b)
        for n,b in catalog.items():write(r/n,b)
        for n in LOCAL_NAMES:
            d=home/'skills'/LOCAL_GROUP/n;d.mkdir(parents=True,mode=0o700)
            write(d/'SKILL.md',read(HOME/'skills'/LOCAL_GROUP/n/'SKILL.md',True))
        write(home/'config.yaml',('plugins:\n  enabled:\n  - '+NAME+'\n  disabled: []\n  auto_update_check_hours: 0\n').encode())
        return probe(home,'isolated')


def replace_config(cfg,old,new):
    req(read(cfg,True)==old,'CONFIG_CONFLICT');mode=stat.S_IMODE(cfg.stat().st_mode);req(mode&0o077==0,'CONFIG_MODE')
    fd,tmp=tempfile.mkstemp(prefix='.msw-pr63-entry-',dir=cfg.parent)
    try:
        with os.fdopen(fd,'wb') as f:f.write(new);f.flush();os.fsync(f.fileno())
        os.chmod(tmp,mode);req(read(cfg,True)==old,'CONFIG_CONFLICT');os.replace(tmp,cfg);req(read(cfg,True)==new,'CONFIG_READBACK')
    finally:
        if os.path.lexists(tmp):os.unlink(tmp)

def swap_init(dest,expected,new):
    target=dest/'__init__.py'
    req(read(target,True)==expected,'INIT_CONFLICT')
    fd,tmp=tempfile.mkstemp(prefix='.msw-router12-',dir=dest)
    try:
        with os.fdopen(fd,'wb') as f:f.write(new);f.flush();os.fsync(f.fileno())
        req(read(target,True)==expected,'INIT_CONFLICT')
        os.replace(tmp,target)
        req(read(target,True)==new,'INIT_READBACK')
        # Force the interpreter to load the new source even if old cache mtimes collide.
        os.utime(target,None)
    finally:
        if os.path.lexists(tmp):os.unlink(tmp)

def run():
    req(os.getenv('RENDER_SERVICE_ID')==SERVICE,'SERVICE');os.umask(0o077);req(all(realdir(p) for p in (BASE,HOME,HOME/'plugins',HOME/'skills')),'HOME');req(PY.is_file(),'PYTHON')
    client=registry_client();identity(client)
    files=pinned(Path(__file__).resolve().with_name('plugin'),PINS);catalog=pinned(HOME/'skills'/RELEASE,ROUTER_PINS,True)
    STATE.mkdir(mode=0o700,exist_ok=True);req(realdir(STATE),'STATE')
    with os.fdopen(os.open(STATE/'lock',os.O_CREAT|os.O_WRONLY|os.O_NOFOLLOW,0o600),'w') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        cfg=HOME/'config.yaml';old=read(cfg,True);updated,changed=append_enabled(old);dest=HOME/'plugins'/NAME
        req(not changed and updated==old and realdir(dest),'EXISTING_ENABLED_REQUIRED')
        previous=read(dest/'__init__.py',True)
        req(sha(previous) in (OLD_INIT,PINS['__init__.py']) and read(dest/'plugin.yaml',True)==files['plugin.yaml'],'EXISTING_CONFLICT')
        print('MSW_PR63_ENTRY PHASE router12_native_trial',flush=True)
        proof=trial(files,catalog)
        print('MSW_PR63_ENTRY PHASE router12_native_trial_passed',flush=True)
        req(read(cfg,True)==old and read(dest/'__init__.py',True)==previous,'CONCURRENT_CHANGE')
        identity(client)
        migrated=sha(previous)==OLD_INIT
        if migrated:
            backup=STATE/'__init__.py.before-msw12'
            if not os.path.lexists(backup):write(backup,previous)
            else:req(read(backup,True)==previous,'BACKUP_CONFLICT')
        try:
            if migrated:swap_init(dest,previous,files['__init__.py'])
            req(pinned(dest,PINS,True)==files and read(cfg,True)==old,'PRODUCTION_READBACK')
            live=probe(HOME,'production')
            req(read(cfg,True)==old,'CONFIG_CHANGED')
        except BaseException:
            if migrated and read(dest/'__init__.py',True)==files['__init__.py']:
                swap_init(dest,files['__init__.py'],previous)
                print('MSW_PR63_ENTRY ROLLBACK previous_router',flush=True)
            raise
        print('MSW_PR63_ENTRY VERIFIED '+json.dumps(dict(proof,routerRelease='PR63+MSW12',productionReadback=live,enabled=True,created=False,migrated=migrated,configDelta='none',catalogUntouched=True,customerChannelsChanged=False),sort_keys=True),flush=True)

if __name__=='__main__':
    try:run()
    except Exception as e:
        code=str(e);print('MSW_PR63_ENTRY HOLD '+(code if type(e) is ValueError and re.fullmatch(r'[A-Z_0-9-]{1,60}',code) else type(e).__name__),flush=True);sys.exit(1)

