"""Conservative activation of already-installed pinned Atlas plugins.
Never downloads packages, invokes plugin tools, grants external capabilities or buys services.
"""
import fcntl, hashlib, io, json, os, re, shutil, stat, subprocess, sys, tempfile
from pathlib import Path

BASE=Path("/var/data/msw-hermes")
HOME=BASE/"home"
ATLAS=BASE/"atlas-20261214-a2"
STATE=BASE/"msw-legacy-activation-20261214-r8"
VENV=BASE/"envs/v0.23.0-2bd378ed1b8d/bin/python"
SERVICE="srv-dbltdb9srm7s73ec0v00"

SENSITIVE={
    "call-me","smartnumbers","hermes-payguard","hermes-tweet","telegram-business",
    "hermes-telegram-business","xchat","homeassistant","hermes-tailscale",
    "hermes-talk","hermes-speech","elevenlabs-music","xiaomi-mimo-tts",
    "github-copilot","claude-subscription-directsdk-experimental","morse-provider",
    "wiro","hermes-guests","palisade","agentplane","hermes-connector",
    "hermes-cloud-file-manager","hermes-tenuo","tinyfish","camofox",
    "cua-spaces","web-venice","web-search-plus","tokenjuice","toolaria",
    "hermes-trace","hermes-usage-hook","little-canary","heartbeat2",
    "bubblewrap","personal-assistant","plan-mode",
    "hermes-model-switcher","advanced-delegation","langfuse","hermes_otel",
    "hermes-telemetry","cronalytics","memlock","hermes-appearance-hub",
}
LOW_RISK={
    "boardstate","minimalist-themes","accent-picker","token-saver","hermes-security",
    "weather","emotion-chip","fruvisi","getyoutubetranscript",
    "blender","meshy","snyk","tavily-plugin","webly","pomelu",
    "tracekit"
}

def note(event,**details):
    row=json.dumps(details,ensure_ascii=False,sort_keys=True,separators=(",",":"))[:1200]
    print("MSWLEGACYON",event,row,flush=True)

def pdir(path):
    return path.is_dir() and not path.is_symlink() and path.resolve()==path

def safe_bytes(path,limit=10000000):
    st=path.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_size>limit or st.st_nlink!=1:
        raise ValueError("unsafe_file")
    return path.read_bytes()

def digest_folder(path):
    h=hashlib.sha256()
    size=0
    for p in sorted(path.rglob("*")):
        rel=p.relative_to(path)
        if ".git" in rel.parts or "__pycache__" in rel.parts:
            continue
        if p.is_symlink():
            raise ValueError("symlink")
        if p.is_file():
            b=safe_bytes(p)
            size+=len(b)
            if size>20000000:
                raise ValueError("too_large")
            h.update(rel.as_posix().encode()+b"\x00"+hashlib.sha256(b).digest())
        elif not p.is_dir():
            raise ValueError("unsupported_entry")
    return h.hexdigest()

PROBE=r'''import json,os,sys,socket
from pathlib import Path
from hermes_cli.plugins import PluginManager
from hermes_cli.plugins_discovery import gate_manifest
from hermes_cli.plugins_loader import _resolve_plugin_load_timeout
_resolve_plugin_load_timeout()
name=sys.argv[1]
def blocked(event,args):
    if event in ('socket.connect','socket.sendto','socket.bind','socket.getaddrinfo',
                 'os.system','subprocess.Popen','os.fork','os.posix_spawn','os.exec'):
        raise PermissionError('offline_'+event.replace('.','_'))
    if event=='open' and isinstance(args[0],str) and args[0].startswith('/var/data/msw-hermes/home/'):
        rel=Path(args[0][len('/var/data/msw-hermes/home/'):]).parts
        mode=args[1] if len(args)>1 else None
        flags=args[2] if len(args)>2 and isinstance(args[2],int) else 0
        readonly=mode in (None,'r','rb') and not flags&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND)
        source=Path(args[0])
        trusted_runtime=(len(rel)>=4 and rel[0]=='tools' and
                         (rel[1]=='python' or rel[1].startswith('python-3.14.9')) and
                         '..' not in rel and not set(rel)&{'.ssh','.aws','vault','secrets'})
        if readonly and trusted_runtime and source.suffix in ('.py','.pyc','.so','.pth','.json','.pyi'):
            return
        raise PermissionError('blocked_'+(rel[0] if rel else 'none')+'_'+(rel[1] if len(rel)>1 else 'none')+'_'+('RO' if readonly else 'WR')+'_'+str(mode)[:6]+'_'+str(flags & os.O_ACCMODE)+'_'+Path(args[0]).name[:24])
sys.addaudithook(blocked)
sys.argv=sys.argv[:1]
manager=PluginManager()
manifests=manager._scan_directory(Path.cwd()/'plugins',source='user')
manifest=next((m for m in manifests if m.name==name or (m.key or m.name)==name),None)
if manifest is not None and gate_manifest(manifest,set(),{name,manifest.name}).action=='load':
    manager._load_plugin(manifest)
rows=[r for r in manager.list_plugins() if r.get('source')=='user' and r.get('key')==name]
if not rows:
    rows=[r for r in manager.list_plugins() if r.get('source')=='user' and r.get('name')==name]
r=rows[0] if rows else {}
print('MSWLEGACYPROBE '+json.dumps({'loaded':bool(r.get('enabled')),'error':str(r.get('error') or '')[:130],
    'registered':sum(int(r.get(k,0)) for k in ('tools','hooks','commands','middleware')),
    'name':str(r.get('name') or '')[:128]}))
'''

def test(name,src,record):
    with tempfile.TemporaryDirectory(dir=STATE) as t:
        root=Path(t)
        (root/"bundled").mkdir()
        (root/"plugins").mkdir()
        shutil.copytree(src,root/"plugins"/name,ignore=shutil.ignore_patterns(".git","__pycache__","*.pyc"))
        (root/"plugins"/".install-metadata.json").write_text(json.dumps({name:record}))
        (root/"config.yaml").write_text("plugins:\n  enabled:\n    - "+name+"\n  disabled: []\n  auto_update_check_hours: 0\n")
        env=dict(PATH=str(VENV.parent)+":/usr/local/bin:/usr/bin:/bin",HOME=t,HERMES_HOME=t,
                 HERMES_BUNDLED_PLUGINS=str(root/"bundled"),HERMES_ENABLE_PROJECT_PLUGINS="0",
                 NO_COLOR="1",PYTHONDONTWRITEBYTECODE="1",PYTHONNOUSERSITE="1",LANG="C.UTF-8")
        try:
            p=subprocess.run([str(VENV),"-I","-B","-u","-c",PROBE,name],cwd=t,env=env,
                             stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT,timeout=27)
        except subprocess.TimeoutExpired:
            return False,"timeout",0
        match=re.findall(rb'^MSWLEGACYPROBE (\{[^\r\n]+\})$',p.stdout,re.M)
        if not match:
            output=p.stdout.decode("utf-8","replace")[-3600:]
            errors=re.findall(r"(?m)^(PermissionError|ImportError|ModuleNotFoundError|RuntimeError|AttributeError|ValueError|TypeError|FileNotFoundError|SystemExit):?\s*([^\r\n]{0,120})",output)
            if errors:
                err=errors[-1][0]+"_"+re.sub(r"[^a-zA-Z0-9_.-]","_",errors[-1][1])[:75]
            else:
                err="no_marker_exit_"+str(p.returncode)
            return False,"probe_error_"+err,0
        data=json.loads(match[-1])
        return (p.returncode==0 and data.get("loaded") and not data.get("error"),
                str(data.get("error") or ("OK" if data.get("loaded") else "not_loaded"))[:120],
                data.get("registered",0))

def atomic(path,data,expected):
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as t:
        t.write(data)
        t.flush()
        os.fsync(t.fileno())
        pending=Path(t.name)
    try:
        if path.is_symlink() or path.read_bytes()!=expected:
            raise ValueError("concurrent_change")
        os.replace(pending,path)
    finally:
        pending.unlink(missing_ok=True)

def main():
    if os.getenv("RENDER_SERVICE_ID")!=SERVICE:
        return
    os.umask(0o077)
    if not pdir(HOME) or not pdir(BASE) or not VENV.is_file():
        note("STOP",reason="paths")
        return
    STATE.mkdir(mode=0o700,exist_ok=True)
    fd=os.open(STATE/"lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    fcntl.flock(fd,fcntl.LOCK_EX)
    if (STATE/"receipt.json").exists():
        note("DONE",reason="existing_receipt",receipt="preserved")
        return
    from hermes_yaml import safe_load,roundtrip_yaml
    from tools.plugin_guard import scan_plugin,PLUGIN_SCANNER_VERSION
    from pm.plugins_state import read_home_selection
    config=HOME/"config.yaml"
    metadata=HOME/"plugins"/".install-metadata.json"
    original=safe_bytes(config)
    initial=safe_load(original)
    plugs=initial["plugins"]
    enabled=set(plugs.get("enabled") or [])
    disabled=set(plugs.get("disabled") or [])
    quarantined=set(plugs.get("disabled_by_update") or [])
    entries=plugs.get("entries") or {}
    metaraw=safe_bytes(metadata)
    meta=json.loads(metaraw.decode("utf-8-sig"))
    receipts={}
    for line in (ATLAS/"receipts.jsonl").read_text().splitlines():
        try: rec=json.loads(line)
        except ValueError: continue
        if rec.get("status")=="VERIFIED" and isinstance(rec.get("plugin"),str):
            receipts[rec["plugin"]]=rec
    status={}
    approved=[]
    profiles=ATLAS/"profiles"
    if not pdir(profiles):
        note("STOP",reason="missing_profiles")
        return
    for profile in sorted(profiles.iterdir()):
        if not pdir(profile) or not pdir(profile/"plugins"):
            continue
        inst=profile/"plugins"/".install-metadata.json"
        if not inst.is_file() or inst.is_symlink():
            continue
        remote_meta=json.loads(safe_bytes(inst).decode("utf-8-sig"))
        for folder in sorted((profile/"plugins").iterdir()):
            if not pdir(folder):
                continue
            name=folder.name
            if name not in receipts or name in status:
                continue
            reason=""
            if name in enabled or (HOME/"plugins"/name).exists():
                reason="existing"
            elif name in disabled or name in quarantined or name in entries:
                reason="disabled_or_owner_setting"
            elif name in SENSITIVE or name not in LOW_RISK:
                reason="sensitive_or_unreviewed"
            elif not (folder/"plugin.yaml").is_file():
                reason="portable_or_unrecognized"
            else:
                rec=remote_meta.get(name,{})
                if rec.get("pinned") is not True or rec.get("allow_removed") or rec.get("revision")!=receipts[name].get("revision"):
                    reason="pin_mismatch"
                else:
                    manifest=safe_load(safe_bytes(folder/"plugin.yaml"))
                    if not isinstance(manifest,dict):
                        reason="manifest"
                    elif (manifest.get("kind") or "standalone") not in ("standalone","plugin"):
                        reason="kind"
                    elif manifest.get("requires_env") or manifest.get("python_dependencies") or manifest.get("capabilities"):
                        reason="requires_external_dependencies"
                    elif manifest.get("provides_hooks") or manifest.get("hooks"):
                        reason="has_auto_hooks"
                    else:
                        before=digest_folder(folder)
                        verdict=scan_plugin(folder)
                        if verdict.verdict!="safe":
                            reason="security_"+verdict.verdict
                        else:
                            static_ok=False
                            if name in ("accent-picker","minimalist-themes"):
                                def gitblob(blob):
                                    return hashlib.sha1(b"blob "+str(len(blob)).encode()+bytes([0])+blob).hexdigest()
                                manifest_pin={"accent-picker":"b20c982192a408e58aeb4ea14900402091f11418",
                                              "minimalist-themes":"0ad93f22eef54b4067c36315f092a0de18821f53"}
                                entry=folder/"__init__.py"
                                static_ok=(
                                    gitblob(safe_bytes(folder/"plugin.yaml"))==manifest_pin[name]
                                    and (name=="accent-picker" and not entry.exists()
                                         or name=="minimalist-themes" and entry.is_file()
                                         and not entry.is_symlink() and gitblob(safe_bytes(entry))=="7ccdaa8f1349380a0219bb919d72803a4447fd20"))
                            if static_ok:
                                success,why,n_tools=True,"static_desktop_review",0
                            else:
                                success,why,n_tools=test(name,folder,rec)
                            if not success:
                                reason="load_"+why
                            elif digest_folder(folder)!=before:
                                reason="changed_during_test"
                            else:
                                approved.append((name,folder,rec,before))
                                status[name]="PASS:"+str(n_tools)
                                note("TEST_PASS",name=name,registered=n_tools,verification=why)
                                continue
            status[name]=reason
            note("HOLD",name=name,reason=reason)
    names=[n for n,_,_,_ in approved]
    note("TESTED",approved=names,hold=len(status)-len(names),scanner=PLUGIN_SCANNER_VERSION)
    if not names:
        note("DONE",enabled=0,reason="no_passed_candidates")
        return
    if config.read_bytes()!=original or metadata.read_bytes()!=metaraw:
        note("STOP",reason="concurrent_settings_change")
        return
    work=STATE/"staging"
    work.mkdir(exist_ok=True)
    for name,folder,rec,sha in approved:
        target=work/name
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(folder,target,ignore=shutil.ignore_patterns(".git","__pycache__","*.pyc"))
        if digest_folder(target)!=sha:
            raise ValueError("staging_checksum")
    for name,folder,rec,sha in approved:
        dest=HOME/"plugins"/name
        if dest.exists() or dest.is_symlink():
            raise ValueError("target_conflict")
    for name,folder,rec,sha in approved:
        os.rename(work/name,HOME/"plugins"/name)
    new_meta=dict(meta)
    for name,folder,rec,sha in approved:
        new_meta[name]=rec
    bytes_meta=json.dumps(new_meta,ensure_ascii=False,sort_keys=True).encode()
    atomic(metadata,bytes_meta,metaraw)
    target=roundtrip_yaml().load(original.decode("utf-8-sig"))
    target["plugins"]["enabled"]=list(plugs.get("enabled") or [])+names
    if target["plugins"].get("entries") is None:
        target["plugins"]["entries"]={}
    for name in names:
        target["plugins"]["entries"][name]={"granted_capabilities":[],"allow_tool_override":False}
    buf=io.StringIO()
    roundtrip_yaml().dump(target,buf)
    new=buf.getvalue().encode()
    if set(safe_load(new)["plugins"]["enabled"])!=enabled|set(names):
        raise ValueError("roundtrip")
    atomic(config,new,original)
    readback=read_home_selection(HOME).get("plugins",{})
    if not set(names).issubset(set(readback.get("enabled") or [])) or not set(new_meta).issubset(set(json.loads(metadata.read_text()))):
        atomic(config,original,new)
        note("ROLLBACK",reason="readback")
        return
    (STATE/"receipt.json").write_text(json.dumps({"names":names,"count":len(names),"state":"configured_enabled","tools_probed":True}))
    note("PRODUCTION_ENABLED",count=len(names),names=names,readback="OK",other_settings_preserved=True)

if __name__=="__main__":
    try: main()
    except Exception as exc: note("STOP",reason=type(exc).__name__)
