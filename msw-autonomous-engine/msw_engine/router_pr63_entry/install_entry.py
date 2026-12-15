#!/usr/bin/env python3
"""Install exactly one local-only planning ingress plugin before Hermes starts.
Never alter the existing router, customer channels, permissions, model configuration or business policy.
"""
from __future__ import annotations
import fcntl, hashlib, json, os, re, stat, subprocess, sys, tempfile
from pathlib import Path
SERVICE='srv-dbltdb9srm7s73ec0v00'
BASE=Path('/var/data/msw-hermes');HOME=BASE/'home';PY=BASE/'envs/v0.23.0-2bd378ed1b8d/bin/python'
STATE=BASE/'msw-pr63-native-entry-20261215';NAME='msw-router-pr63-entry';RELEASE='msw-skills-router-pl-pr63'
PINS={'__init__.py':'95a087299916907db7c38101482d0920e11fd2c7a9ace2612e9b1acfaf0d8481','plugin.yaml':'248aeeca18d062c0caa32e978e7b2c480392c44fdefb10f1ef093d777b0efbae'}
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
import json,sys
from types import SimpleNamespace
from hermes_cli.plugins import get_plugin_manager
from agent.turn_context import _collect_pre_llm_call_context
m=get_plugin_manager();m.discover_and_load()
name='msw-router-pr63-entry';found=[p for p in m.list_plugins() if p.get('name')==name]
if len(found)!=1 or not found[0].get('enabled') or found[0].get('error') or found[0].get('version')!='1.0.0':raise SystemExit(4)
def run(text,platform='cli',parent=''):
    a=SimpleNamespace(session_id='msw-pr63-entry-synthetic',model='synthetic-no-provider',platform=platform,_parent_session_id=parent,_user_id='',_persist_disabled=False)
    blocks=[];ctx=_collect_pre_llm_call_context(a,effective_task_id='synthetic',turn_id='synthetic',original_user_message=text,messages=[],conversation_history=[],blocks=blocks)
    if ctx:raise SystemExit(5)
    if not blocks:return None
    if len(blocks)!=1 or not blocks[0].startswith('MSW ROUTER —'):raise SystemExit(6)
    return json.loads(blocks[0][blocks[0].index('{'):])
valid=[('Dobierz instrukcję dla zadania: Napraw formularz ze zdjęciami i walidacją błędów.','CANDIDATES_ONLY','form-handling'),('MSW ROUTER: Zaplanuj pozycjonowanie lokalne strony serwisu technicznego w Warszawie.','CANDIDATES_ONLY','programmatic-seo'),('MSW ROUTER: Zweryfikuj otrzymaną wycenę naprawy jacuzzi.','NO_MATCH',None),('MSW ROUTER: Zdiagnozuj awarię samochodu i jacuzzi.','NO_MATCH',None),('MSW ROUTER: Wyślij SMS do klienta.','NO_MATCH',None),('MSW ROUTER: test@example.invalid, napraw formularz','PRIVATE_INPUT_REFUSED',None),('MSW ROUTER:','INVALID_INPUT',None)]
for idx,(q,expected,candidate) in enumerate(valid):
    x=run(q)
    if not x or x['status']!=expected or x['candidateIds']!=([candidate] if candidate else []) or x['actionsExecuted'] or x['modelCalls'] or x['costUsd'] or not x['reviewRequired']:raise SystemExit(20+idx)
for q,platform,parent in [('Napraw formularz','cli',''),('MSW ROUTER: Napraw formularz','telegram',''),('MSW ROUTER: Napraw formularz','api_server',''),('MSW ROUTER: Napraw formularz','cli','parent')]:
    if run(q,platform,parent) is not None:raise SystemExit(8)
print('MSW_PR63_ENTRY_TRIAL '+json.dumps({'nativeHook':True,'nativePlugin':True,'hookCases':len(valid)+4,'modelCalls':0,'externalActions':False,'mode':'isolated_native_core'},sort_keys=True))
'''

def trial(files,catalog):
    with tempfile.TemporaryDirectory(dir=STATE,prefix='trial-') as td:
        home=Path(td);p=home/'plugins'/NAME;p.mkdir(parents=True,mode=0o700);r=home/'skills'/RELEASE;r.mkdir(parents=True,mode=0o700)
        for n,b in files.items():write(p/n,b)
        for n,b in catalog.items():write(r/n,b)
        write(home/'config.yaml',('plugins:\n  enabled:\n  - '+NAME+'\n  disabled: []\n  auto_update_check_hours: 0\n').encode())
        env={'HOME':str(home),'HERMES_HOME':str(home),'PATH':str(PY.parent)+':'+os.environ.get('PATH','/usr/local/bin:/usr/bin:/bin'),'LANG':'C.UTF-8','HERMES_ENABLE_PROJECT_PLUGINS':'0','PYTHONDONTWRITEBYTECODE':'1','NO_COLOR':'1'}
        proc=subprocess.run([str(PY),'-I','-B','-c',TRIAL],cwd=home,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=70)
        prefix=b'MSW_PR63_ENTRY_TRIAL ';req(proc.returncode==0 and prefix in proc.stdout,'NATIVE_TRIAL_'+str(proc.returncode))
        out=json.loads(proc.stdout.rsplit(prefix,1)[1].splitlines()[0]);req(out=={'nativeHook':True,'nativePlugin':True,'hookCases':11,'modelCalls':0,'externalActions':False,'mode':'isolated_native_core'},'NATIVE_TRIAL_RESULT');return out

def replace_config(cfg,old,new):
    req(read(cfg,True)==old,'CONFIG_CONFLICT');mode=stat.S_IMODE(cfg.stat().st_mode);req(mode&0o077==0,'CONFIG_MODE')
    fd,tmp=tempfile.mkstemp(prefix='.msw-pr63-entry-',dir=cfg.parent)
    try:
        with os.fdopen(fd,'wb') as f:f.write(new);f.flush();os.fsync(f.fileno())
        os.chmod(tmp,mode);req(read(cfg,True)==old,'CONFIG_CONFLICT');os.replace(tmp,cfg);req(read(cfg,True)==new,'CONFIG_READBACK')
    finally:
        if os.path.lexists(tmp):os.unlink(tmp)

def run():
    req(os.getenv('RENDER_SERVICE_ID')==SERVICE,'SERVICE');os.umask(0o077);req(all(realdir(p) for p in (BASE,HOME,HOME/'plugins',HOME/'skills')),'HOME');req(PY.is_file(),'PYTHON')
    files=pinned(Path(__file__).resolve().with_name('plugin'),PINS);catalog=pinned(HOME/'skills'/RELEASE,ROUTER_PINS,True)
    STATE.mkdir(mode=0o700,exist_ok=True);req(realdir(STATE),'STATE')
    with os.fdopen(os.open(STATE/'lock',os.O_CREAT|os.O_WRONLY|os.O_NOFOLLOW,0o600),'w') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        cfg=HOME/'config.yaml';old=read(cfg,True);updated,changed=append_enabled(old);dest=HOME/'plugins'/NAME
        print('MSW_PR63_ENTRY PHASE native_trial',flush=True)
        proof=trial(files,catalog)
        print('MSW_PR63_ENTRY PHASE native_trial_passed',flush=True)
        created=False
        if os.path.lexists(dest):req(pinned(dest,PINS,True)==files,'EXISTING_CONFLICT')
        else:
            with tempfile.TemporaryDirectory(dir=STATE,prefix='stage-') as td:
                stage=Path(td)/NAME;stage.mkdir(mode=0o700)
                for n,b in files.items():write(stage/n,b)
                req(not os.path.lexists(dest) and stage.stat().st_dev==(HOME/'plugins').stat().st_dev,'DEST_CONFLICT');stage.rename(dest);created=True
        if changed:
            backup=STATE/'config-before-enable.yaml'
            if not os.path.lexists(backup):write(backup,old)
            else:req(read(backup,True)==old,'BACKUP_CONFLICT')
            replace_config(cfg,old,updated)
        else:req(read(cfg,True)==old,'CONFIG_CONFLICT')
        req(pinned(dest,PINS,True)==files and _yaml_codec()[0](read(cfg,True))['plugins']['enabled'].count(NAME)==1,'PRODUCTION_READBACK')
        print('MSW_PR63_ENTRY VERIFIED '+json.dumps(dict(proof,created=created,enabled=True,configDelta='single_plugin_enable' if changed else 'none',catalogUntouched=True,customerChannelsChanged=False),sort_keys=True),flush=True)

if __name__=='__main__':
    try:run()
    except Exception as e:
        code=str(e);print('MSW_PR63_ENTRY HOLD '+(code if type(e) is ValueError and re.fullmatch(r'[A-Z_0-9-]{1,60}',code) else type(e).__name__),flush=True);sys.exit(1)
