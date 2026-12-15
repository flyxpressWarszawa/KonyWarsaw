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


# Atlas batch: pinned Nous Research Inbox, with a privacy-preserving chat interface.
# The upstream CLI is preserved for the operator. Chat returns counts only.
INBOX_STATE=BASE/"msw-atlas-inbox-20261214-r1"
INBOX_REV="f9fd3a3f3990369e7a8b01eccc7fd2eba9f10bc7"
INBOX_PINS={
    "plugin.yaml":"5aec21d5c444c9017eff35b33cdb5049d7de65a9",
    "__init__.py":"f712209c6464e7b5c6c893b04e6b744b9accc972",
    "cli.py":"be977c368376b6e32ea178c110567e009a5d55f1",
    "report.py":"fb04f89268873f262b5ce55a9e506b40e66f2e1e",
    "collectors.py":"8893993c368e0265b16aa9c152767c105abdb586",
    "LICENSE":"5700b997827973cb0eb6d84a2782bb08a5872434",
}
INBOX_WRAPPER=r'''"""MSW adaptation of the MIT-licensed Nous Research Inbox (2026).
Full read-only report: operator CLI. In-chat command: aggregate counts only.
No background hooks, messaging, or model tools are registered.
"""
import json

def _summary(raw_args=""):
    from .report import build_inbox
    data=build_inbox()
    return json.dumps({
        "needs_attention":len(data.get("attention") or []),
        "in_progress":len(data.get("in_progress") or []),
        "finished_undelivered":len(data.get("finished_undelivered") or []),
        "scheduled":sum(bool(x.get("enabled") and not x.get("paused") and x.get("next_run_at")) for x in data.get("cron") or []),
        "open_sessions":len(data.get("sessions") or []),
        "unavailable_sources":sum(x!="read" for x in (data.get("sources") or {}).values()),
    },ensure_ascii=False)

def register(ctx):
    from .cli import DESCRIPTION,HELP,handle,setup_parser
    ctx.register_cli_command("inbox",help=HELP,setup_fn=setup_parser,
        handler_fn=handle,description=DESCRIPTION)
    ctx.register_command("inbox",handler=_summary,
        description="MSW: read-only aggregate counts for work, cron and sessions; no conversation contents.",
        args_hint="")
'''
INBOX_FIXTURE=r'''import importlib.util,json,os,sys
from pathlib import Path
src=Path(sys.argv[1])
def deny_external(event,args):
    if event in ("socket.connect","socket.sendto","socket.bind","socket.getaddrinfo",
                 "os.system","subprocess.Popen","os.fork","os.posix_spawn","os.exec"):
        raise PermissionError("offline")
    if event=="open" and isinstance(args[0],str) and args[0].startswith("/var/data/msw-hermes/home/"):
        rel=Path(args[0][len("/var/data/msw-hermes/home/"):]).parts
        flags=args[2] if len(args)>2 and isinstance(args[2],int) else 0
        mode=args[1] if len(args)>1 else None
        readonly=mode in (None,"r","rb") and not flags&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND)
        if readonly and len(rel)>=4 and rel[0]=="tools" and (rel[1]=="python" or rel[1].startswith("python-3.14.9")) and ".." not in rel and not set(rel)&{".ssh",".aws","vault","secrets"} and Path(args[0]).suffix in (".py",".pyc",".so",".pth",".json",".pyi"):
            return
        raise PermissionError("production_home")
sys.addaudithook(deny_external)
spec=importlib.util.spec_from_file_location("msw_inbox_fixture",src/"__init__.py",submodule_search_locations=[str(src)])
m=importlib.util.module_from_spec(spec)
sys.modules[spec.name]=m
spec.loader.exec_module(m)
out=m._summary("")
d=json.loads(out)
assert d["needs_attention"]==1 and d["scheduled"]==1 and d["in_progress"]==0
assert "PRIVATE_FIXTURE" not in out
assert set(d)=={"needs_attention","in_progress","finished_undelivered","scheduled","open_sessions","unavailable_sources"}
print("MSWINBOX_FIXTURE_OK")
'''

def inbox_note(event,**details):
    print("MSWINBOX",event,json.dumps(details,sort_keys=True,separators=(",",":"))[:900],flush=True)

def inbox_blob(data):
    return hashlib.sha1(b"blob "+str(len(data)).encode()+bytes([0])+data).hexdigest()

def activate_inbox():
    if os.getenv("RENDER_SERVICE_ID")!=SERVICE:
        return
    os.umask(0o077)
    if not pdir(HOME) or not pdir(BASE) or not VENV.is_file():
        inbox_note("STOP",reason="paths")
        return
    INBOX_STATE.mkdir(mode=0o700,exist_ok=True)
    fd=os.open(INBOX_STATE/"lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    fcntl.flock(fd,fcntl.LOCK_EX)
    if (INBOX_STATE/"receipt.json").exists():
        inbox_note("DONE",reason="existing_receipt")
        return
    from hermes_yaml import safe_load,roundtrip_yaml
    from tools.plugin_guard import scan_plugin,PLUGIN_SCANNER_VERSION
    from pm.plugins_state import read_home_selection
    import copy
    config=HOME/"config.yaml"
    plugins=HOME/"plugins"
    metadata=plugins/".install-metadata.json"
    dest=plugins/"inbox"
    original=safe_bytes(config)
    metaraw=safe_bytes(metadata)
    initial=safe_load(original)
    plugs=initial["plugins"]
    enabled=list(plugs.get("enabled") or [])
    entries=plugs.get("entries") or {}
    meta=json.loads(metaraw.decode("utf-8-sig"))
    if ("inbox" in enabled or "inbox" in entries or "inbox" in meta
        or "inbox" in (plugs.get("disabled") or [])
        or "inbox" in (plugs.get("disabled_by_update") or [])
        or os.path.lexists(dest)):
        inbox_note("HOLD",reason="existing_or_owner_setting")
        return
    for other in plugins.iterdir():
        if not pdir(other):
            continue
        for manifest_path in (other/"plugin.yaml",other/"plugin.json"):
            if not manifest_path.is_file():
                continue
            manifest=safe_load(safe_bytes(manifest_path))
            if isinstance(manifest,dict) and (manifest.get("name")=="inbox" or "inbox" in (manifest.get("provides_commands") or [])):
                inbox_note("HOLD",reason="manifest_collision")
                return
    src=ATLAS/"profiles"/"atlas"/"plugins"/"inbox"
    if not pdir(src):
        inbox_note("HOLD",reason="source_missing")
        return
    receipts=[json.loads(line) for line in (ATLAS/"receipts.jsonl").read_text().splitlines() if line.strip()]
    if not any(x.get("plugin")=="inbox" and x.get("status")=="VERIFIED" and x.get("revision")==INBOX_REV for x in receipts):
        inbox_note("HOLD",reason="receipt_mismatch")
        return
    rec=json.loads(safe_bytes(src.parent/".install-metadata.json").decode("utf-8-sig")).get("inbox",{})
    if rec.get("revision")!=INBOX_REV or rec.get("pinned") is not True or rec.get("allow_removed"):
        inbox_note("HOLD",reason="source_pin_mismatch")
        return
    inputs={}
    for filename,pin in INBOX_PINS.items():
        data=safe_bytes(src/filename)
        if inbox_blob(data)!=pin:
            inbox_note("HOLD",reason="blob_mismatch",file=filename)
            return
        inputs[filename]=data
    upstream=scan_plugin(src)
    if upstream.verdict!="safe":
        inbox_note("HOLD",reason="upstream_security_"+upstream.verdict)
        return
    work=Path(tempfile.mkdtemp(prefix="batch-",dir=INBOX_STATE))
    stage=work/"inbox"
    stage.mkdir(mode=0o700)
    for filename,data in inputs.items():
        if filename=="__init__.py":
            data=INBOX_WRAPPER.encode()
        elif filename=="plugin.yaml":
            data=data.replace(b"version: 0.1.1",b"version: 0.1.1+msw.1",1)
            if b"version: 0.1.1+msw.1" not in data:
                inbox_note("HOLD",reason="manifest_version")
                return
        if filename.endswith(".py"):
            compile(data,filename,"exec")
        (stage/filename).write_bytes(data)
    local=scan_plugin(stage)
    if local.verdict!="safe":
        inbox_note("HOLD",reason="local_security_"+local.verdict)
        return
    stagehash=digest_folder(stage)
    localrec=dict(rec)
    localrec["msw_local_variant"]="inbox-counts-only-chat-v1"
    localrec["msw_upstream_revision"]=INBOX_REV
    localrec["msw_tree_sha256"]=stagehash
    loaded,why,count=test("inbox",stage,localrec)
    if not loaded or count<1:
        inbox_note("HOLD",reason="isolated_registration",registered=count,detail=str(why)[:120])
        return
    fixture=work/"fixture"
    fixture.mkdir(mode=0o700)
    (fixture/"cron").mkdir()
    (fixture/"cron"/"jobs.json").write_text(json.dumps({"jobs":[
        {"id":"fixture","name":"PRIVATE_FIXTURE","enabled":True,"last_status":"failed",
         "last_error":"PRIVATE_FIXTURE","next_run_at":"2030-01-01T00:00:00Z"}]}))
    env=dict(PATH=str(VENV.parent)+":/usr/local/bin:/usr/bin:/bin",HOME=str(fixture),
        HERMES_HOME=str(fixture),HERMES_KANBAN_HOME=str(fixture),
        HERMES_KANBAN_DB=str(fixture/"kanban.db"),PYTHONDONTWRITEBYTECODE="1",
        PYTHONNOUSERSITE="1",HERMES_ENABLE_PROJECT_PLUGINS="0",NO_COLOR="1",LANG="C.UTF-8")
    probe=subprocess.run([str(VENV),"-I","-B","-u","-c",INBOX_FIXTURE,str(stage)],
        cwd=fixture,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=27)
    if probe.returncode!=0 or b"MSWINBOX_FIXTURE_OK" not in probe.stdout:
        inbox_note("HOLD",reason="offline_privacy_fixture",returncode=probe.returncode)
        return
    if digest_folder(stage)!=stagehash or config.read_bytes()!=original or metadata.read_bytes()!=metaraw or os.path.lexists(dest):
        inbox_note("HOLD",reason="concurrent_change")
        return
    target=roundtrip_yaml().load(original.decode("utf-8-sig"))
    target["plugins"]["enabled"]=enabled+["inbox"]
    if target["plugins"].get("entries") is None:
        target["plugins"]["entries"]={}
    target["plugins"]["entries"]["inbox"]={"granted_capabilities":[],"allow_tool_override":False}
    buf=io.StringIO()
    roundtrip_yaml().dump(target,buf)
    new=buf.getvalue().encode()
    expected=copy.deepcopy(initial)
    expected["plugins"]["enabled"]=enabled+["inbox"]
    if expected["plugins"].get("entries") is None:
        expected["plugins"]["entries"]={}
    expected["plugins"]["entries"]["inbox"]={"granted_capabilities":[],"allow_tool_override":False}
    if safe_load(new)!=expected:
        inbox_note("HOLD",reason="config_roundtrip")
        return
    new_meta=dict(meta)
    new_meta["inbox"]=localrec
    new_meta_bytes=json.dumps(new_meta,ensure_ascii=False,sort_keys=True).encode()
    (work/"config.before").write_bytes(original)
    (work/"metadata.before").write_bytes(metaraw)
    inbox_note("TEST_PASS",source_files=len(inputs),registered=count,fixture="counts_only",scanner=PLUGIN_SCANNER_VERSION)
    installed=False
    try:
        if config.read_bytes()!=original or metadata.read_bytes()!=metaraw or os.path.lexists(dest):
            raise ValueError("concurrent_change")
        os.rename(stage,dest)
        installed=True
        atomic(metadata,new_meta_bytes,metaraw)
        atomic(config,new,original)
        readback=read_home_selection(HOME).get("plugins",{})
        if "inbox" not in (readback.get("enabled") or []) or safe_load(config.read_bytes())!=expected or json.loads(metadata.read_text())!=new_meta or digest_folder(dest)!=stagehash:
            raise ValueError("readback")
        receipt={"name":"inbox","version":"0.1.1+msw.1","state":"configured_enabled",
            "upstream_revision":INBOX_REV,"tree_sha256":stagehash,"registered":count,
            "fixture":"counts_only","readback":"OK"}
        (INBOX_STATE/"receipt.json").write_text(json.dumps(receipt,sort_keys=True))
    except Exception as exc:
        # Never overwrite concurrent owner changes; leave evidence for reconciliation.
        try:
            if config.read_bytes()==new:
                atomic(config,original,new)
            if config.read_bytes()==original and metadata.read_bytes()==new_meta_bytes:
                atomic(metadata,metaraw,new_meta_bytes)
            if installed and config.read_bytes()==original and metadata.read_bytes()==metaraw and digest_folder(dest)==stagehash:
                os.rename(dest,work/"rolled_back_inbox")
            inbox_note("ROLLBACK",reason=type(exc).__name__,config_restored=config.read_bytes()==original,
                metadata_restored=metadata.read_bytes()==metaraw)
        except Exception as rollback_exc:
            inbox_note("HOLD",reason="rollback_requires_review",detail=type(rollback_exc).__name__)
        return
    inbox_note("PRODUCTION_ENABLED",name="inbox",version="0.1.1+msw.1",registered=count,
        readback="OK",other_settings_preserved=True,chat="counts_only",operator_cli=True)

if __name__=="__main__":
    try: main()
    except Exception as exc: note("STOP",reason=type(exc).__name__)
    try: activate_inbox()
    except Exception as exc: inbox_note("STOP",reason=type(exc).__name__)


# Token Saver: deliberately limited MSW adaptation, not the upstream full plugin.
TOKEN_STATE=BASE/"msw-atlas-token-saver-20261214-r1"
TOKEN_REV="dcc7cb1c391f30db32c9131c355b2b189a6293c3"
TOKEN_PINS={"plugin.yaml":"4d240e8786fd1245ee0be54e432b63fbbf85a64f", "__init__.py":"ad03f11888d2369d4fa23631768425cec2e218ab", "pricing.py":"942986f90ddc21c5b21451a04f30f8efeca07ea7", "LICENSE":"25592370d1acacd177cfda960f7f9ca36738f5d2"}
TOKEN_CODE=r'''"""MSW local-counts adaptation of MIT-licensed Token Saver (Hiutaky, 2026).
No pricing refresh, HTTP listener, persistence, model identifiers or prompt data.
"""
import json
from threading import Lock

_lock = Lock()
_totals = dict(requests=0, input_tokens=0, output_tokens=0, total_tokens=0)


def _n(usage, key):
    value = usage.get(key)
    return value if type(value) is int and 0 <= value <= 10**9 else 0


def _record(**kwargs):
    usage = kwargs.get('usage')
    if type(usage) is not dict or not any(type(usage.get(k)) is int and 0 <= usage[k] <= 10**9 for k in ('prompt_tokens','input_tokens','output_tokens','total_tokens')):
        return
    incoming = _n(usage, 'prompt_tokens') or sum(_n(usage, k) for k in ('input_tokens','cache_read_tokens','cache_write_tokens'))
    outgoing = _n(usage, 'output_tokens')
    total = _n(usage, 'total_tokens') or incoming + outgoing
    with _lock:
        _totals['requests'] += 1
        _totals['input_tokens'] += incoming
        _totals['output_tokens'] += outgoing
        _totals['total_tokens'] += total


def _summary(raw_args=''):
    with _lock:
        return json.dumps(dict(_totals, scope='process_only', pricing='disabled', persistence=False), sort_keys=True)


def register(ctx):
    ctx.register_hook('post_api_request', _record)
    ctx.register_command('token-saver', _summary, description='MSW: local aggregate token counts; no network or billing estimate.', args_hint='')
'''
TOKEN_CODE_SHA="14e484bc02184089134c234b4e89ca33d4302db59007207d9f53be6fce873986"
TOKEN_FIXTURE=r'''import json,sys,runpy
from pathlib import Path
src=Path(sys.argv[1]); data=src.read_bytes()
def deny(event,args):
    if event.startswith(('socket.','subprocess.')) or event in ('os.system','os.fork','os.posix_spawn','os.exec','os.rename','os.remove','os.mkdir'):
        raise PermissionError('offline_fixture')
    if event=='open' and len(args)>2 and isinstance(args[2],int):
        import os
        if args[2]&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND):raise PermissionError('write_fixture')
import threading
sys.addaudithook(deny)
ns={'__name__':'msw_token_fixture'};exec(compile(data,'token-saver','exec'),ns)
class C:
    def __init__(self):self.h={};self.c={}
    def register_hook(self,n,f):self.h[n]=f
    def register_command(self,n,f,**kw):self.c[n]=f
c=C();ns['register'](c)
assert list(c.h)==['post_api_request'] and list(c.c)==['token-saver']
h=c.h['post_api_request'];cmd=c.c['token-saver']
assert json.loads(cmd())['requests']==0
h(usage={'input_tokens':7,'cache_read_tokens':3,'output_tokens':2},model='PRIVATE_FIXTURE',prompt='PRIVATE_FIXTURE')
assert json.loads(cmd())['total_tokens']==12 and 'PRIVATE_FIXTURE' not in cmd()
h(usage={'prompt_tokens':20,'input_tokens':5,'output_tokens':4,'total_tokens':24})
assert json.loads(cmd())['total_tokens']==36 and json.loads(cmd())['input_tokens']==30
h(usage={'input_tokens':'bad','output_tokens':-1});h(usage={'total_tokens':True});h(usage=None)
assert json.loads(cmd('refresh'))['requests']==2 and json.loads(cmd())['pricing']=='disabled' and json.loads(cmd())['persistence'] is False
print('MSWTOKENSAVER_FIXTURE_OK')
'''

def token_note(event,**details):
    print('MSWTOKENSAVER',event,json.dumps(details,sort_keys=True,separators=(',',':'))[:900],flush=True)

def activate_token_saver():
    if os.getenv('RENDER_SERVICE_ID')!=SERVICE:return
    os.umask(0o077)
    if not pdir(HOME) or not pdir(BASE) or not VENV.is_file():return token_note('HOLD',reason='paths')
    TOKEN_STATE.mkdir(mode=0o700,exist_ok=True)
    if not pdir(TOKEN_STATE) or TOKEN_STATE.stat().st_uid!=os.geteuid() or TOKEN_STATE.stat().st_mode&0o077:return token_note('HOLD',reason='state_path')
    with os.fdopen(os.open(TOKEN_STATE/'lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600),'w') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if (TOKEN_STATE/'receipt.json').exists():return token_note('DONE',reason='existing_receipt')
        _activate_token_saver_locked()

def _activate_token_saver_locked():
    import copy
    from hermes_yaml import safe_load,roundtrip_yaml
    from tools.plugin_guard import scan_plugin,PLUGIN_SCANNER_VERSION
    from pm.plugins_state import read_home_selection
    name='token-saver';plugins=HOME/'plugins';config=HOME/'config.yaml';metadata=plugins/'.install-metadata.json';dest=plugins/name
    original=safe_bytes(config);metaraw=safe_bytes(metadata)
    initial=safe_load(original);plugs=initial['plugins'];meta=json.loads(metaraw.decode('utf-8-sig'))
    if re.search(rb'(?im)^\s*scan_on_install:\s*(false|no|off|0)\b',original):return token_note('HOLD',reason='scanner_disabled')
    enabled=list(plugs.get('enabled') or []);entries=plugs.get('entries') or {}
    for alias in (name,'token-cost'):
        if alias in enabled or alias in entries or alias in meta or alias in (plugs.get('disabled') or []) or alias in (plugs.get('disabled_by_update') or []) or os.path.lexists(plugins/alias):return token_note('HOLD',reason='existing_or_owner_setting',name=alias)
    for other in plugins.iterdir():
        if not pdir(other):continue
        for mp in (other/'plugin.yaml',other/'plugin.json'):
            if not mp.is_file():continue
            manifest=safe_load(safe_bytes(mp))
            if not isinstance(manifest,dict):continue
            if manifest.get('name') in (name,'token-cost') or any(name in (manifest.get(k) or []) for k in ('commands','provides_commands')):return token_note('HOLD',reason='manifest_collision')
    src=ATLAS/'profiles'/'atlas'/'plugins'/name
    if not pdir(src):return token_note('HOLD',reason='source_missing')
    receipts=[json.loads(line) for line in safe_bytes(ATLAS/'receipts.jsonl').decode().splitlines() if line.strip()]
    if not any(x.get('plugin')==name and x.get('status')=='VERIFIED' and x.get('revision')==TOKEN_REV for x in receipts):return token_note('HOLD',reason='receipt_mismatch')
    rec=json.loads(safe_bytes(src.parent/'.install-metadata.json').decode('utf-8-sig')).get(name,{})
    if rec.get('revision')!=TOKEN_REV or rec.get('pinned') is not True or rec.get('allow_removed'):return token_note('HOLD',reason='source_pin_mismatch')
    inputs={}
    for filename,pin in TOKEN_PINS.items():
        data=safe_bytes(src/filename)
        if inbox_blob(data)!=pin:return token_note('HOLD',reason='blob_mismatch',file=filename)
        inputs[filename]=data
    if scan_plugin(src).verdict!='safe':return token_note('HOLD',reason='upstream_scanner')
    if hashlib.sha256(TOKEN_CODE.encode()).hexdigest()!=TOKEN_CODE_SHA:return token_note('HOLD',reason='local_code_pin')
    manifest=safe_load(inputs['plugin.yaml'])
    if manifest.get('name')!=name or str(manifest.get('version'))!='1.1.0':return token_note('HOLD',reason='manifest')
    # Only the reviewed, network-free local implementation is installed. No upstream auto-exec or UI assets.
    manifest.update(version='1.1.0+msw.1',description='MSW local aggregate token counts; process memory only; no price refresh or HTTP listener.',hooks=['post_api_request'],commands=[name],license='MIT')
    if 'provides_hooks' in manifest:manifest['provides_hooks']=['post_api_request']
    work=Path(tempfile.mkdtemp(prefix='batch-',dir=TOKEN_STATE));stage=work/name;stage.mkdir(mode=0o700)
    (stage/'plugin.yaml').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    (stage/'__init__.py').write_text(TOKEN_CODE)
    (stage/'LICENSE').write_bytes(inputs['LICENSE'])
    compile(TOKEN_CODE,'token-saver','exec')
    verdict=scan_plugin(stage)
    if verdict.verdict!='safe':return token_note('HOLD',reason='local_scanner_'+verdict.verdict)
    stagehash=digest_folder(stage);localrec=dict(rec)
    localrec.update(msw_local_variant='token-saver-local-counts-v1',msw_upstream_revision=TOKEN_REV,msw_tree_sha256=stagehash)
    loaded,why,count=test(name,stage,localrec)
    if not loaded or count<2:return token_note('HOLD',reason='isolated_registration',registered=count,detail=str(why)[:120])
    env=dict(PATH=str(VENV.parent)+':/usr/local/bin:/usr/bin:/bin',HOME=str(work),HERMES_HOME=str(work),PYTHONDONTWRITEBYTECODE='1',HERMES_ENABLE_PROJECT_PLUGINS='0',NO_COLOR='1',LANG='C.UTF-8')
    probe=subprocess.run([str(VENV),'-I','-B','-u','-c',TOKEN_FIXTURE,str(stage/'__init__.py')],cwd=work,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=27)
    if probe.returncode!=0 or b'MSWTOKENSAVER_FIXTURE_OK' not in probe.stdout:return token_note('HOLD',reason='offline_fixture',returncode=probe.returncode)
    if digest_folder(stage)!=stagehash or config.read_bytes()!=original or metadata.read_bytes()!=metaraw or os.path.lexists(dest):return token_note('HOLD',reason='concurrent_change')
    target=roundtrip_yaml().load(original.decode('utf-8-sig'));expected=copy.deepcopy(initial)
    for obj in (target,expected):
        obj['plugins']['enabled']=enabled+[name]
        if obj['plugins'].get('entries') is None:obj['plugins']['entries']={}
        obj['plugins']['entries'][name]={'granted_capabilities':[],'allow_tool_override':False}
    buf=io.StringIO();roundtrip_yaml().dump(target,buf);new=buf.getvalue().encode()
    if safe_load(new)!=expected:return token_note('HOLD',reason='config_roundtrip')
    new_meta=dict(meta);new_meta[name]=localrec;new_meta_bytes=json.dumps(new_meta,ensure_ascii=False,sort_keys=True).encode()
    (work/'config.before').write_bytes(original);(work/'metadata.before').write_bytes(metaraw)
    token_note('TEST_PASS',source_files=len(inputs),registered=count,fixture='counts_only_no_network',scanner=PLUGIN_SCANNER_VERSION)
    installed=False
    try:
        if config.read_bytes()!=original or metadata.read_bytes()!=metaraw or os.path.lexists(dest):raise ValueError('concurrent_change')
        os.rename(stage,dest);installed=True
        atomic(metadata,new_meta_bytes,metaraw);atomic(config,new,original)
        selection=read_home_selection(HOME).get('plugins',{})
        if name not in (selection.get('enabled') or []) or safe_load(config.read_bytes())!=expected or json.loads(metadata.read_text())!=new_meta or digest_folder(dest)!=stagehash:raise ValueError('readback')
        receipt={'name':name,'version':'1.1.0+msw.1','state':'configured_enabled','upstream_revision':TOKEN_REV,'tree_sha256':stagehash,'registered':count,'fixture':'counts_only_no_network','readback':'OK'}
        with (TOKEN_STATE/'receipt.json').open('x') as f:json.dump(receipt,f,sort_keys=True)
    except Exception as exc:
        try:
            if config.read_bytes()==new:atomic(config,original,new)
            if config.read_bytes()==original and metadata.read_bytes()==new_meta_bytes:atomic(metadata,metaraw,new_meta_bytes)
            if installed and config.read_bytes()==original and metadata.read_bytes()==metaraw and digest_folder(dest)==stagehash:os.rename(dest,work/'rolled_back_token_saver')
            token_note('ROLLBACK',reason=type(exc).__name__,config_restored=config.read_bytes()==original,metadata_restored=metadata.read_bytes()==metaraw)
        except Exception as e:token_note('HOLD',reason='rollback_requires_review',detail=type(e).__name__)
        return
    token_note('PRODUCTION_ENABLED',name=name,version='1.1.0+msw.1',registered=count,readback='OK',mode='local_counts_only',other_settings_preserved=True)

if __name__=="__main__":
    try:activate_token_saver()
    except Exception as exc:token_note('STOP',reason=type(exc).__name__)

# Cronalytics: deliberately limited MSW adaptation, not the upstream full plugin.
CRON_STATE=BASE/"msw-atlas-cronalytics-20261214-r1"
CRON_REV="f72f0d0166fdc7123ae0aa2a21f4f4d3eb6dff61"
CRON_PINS={"plugin.yaml":"dfca4e27ad77dacd59ad9610954e83f7abde0c75","__init__.py":"ad928334946c3168b6343ef2e83b60b5a3179d05","LICENSE":"afc67a361212de61658cb4b4cbbf212579b2fa21","cronalytics/ingester.py":"19e34fa5b334dd91ddc77aeb2cda9d29499dd47d","cronalytics/config.py":"6c1038c0beeaa6cd506b158189b681fd1d4959e8","cronalytics/scanner.py":"4980c1b084e851eae2a075da43b37a9bf97317ba","cronalytics/facts.py":"78f9d74420ccfeb1dc0d0fbd468ba15c354ef349"}
CRON_CODE=r'''"""MSW counts-only adaptation of MIT-licensed Cronalytics (8bit64k, 2026).
No database, backfill, disk writes, external calls or session identifiers.
"""
import json
from threading import Lock

_lock = Lock()
_counts = dict(cron_end_events=0, completed=0, not_completed=0, interrupted=0, unknown=0)


def _record(platform='', completed=None, interrupted=False, **_):
    if type(platform) is not str or platform != 'cron':
        return
    if interrupted is True:
        category = 'interrupted'
    elif completed is True:
        category = 'completed'
    elif completed is False:
        category = 'not_completed'
    else:
        category = 'unknown'
    with _lock:
        _counts['cron_end_events'] += 1
        _counts[category] += 1


def _summary(raw_args=''):
    with _lock:
        return json.dumps(dict(_counts, scope='process_only', persistence=False, billing='not_measured'), sort_keys=True)


def register(ctx):
    ctx.register_hook('on_session_end', _record)
    ctx.register_command('cronalytics', _summary, description='MSW: aggregate cron completion events, no history or identifiers.', args_hint='')
'''
CRON_CODE_SHA="8ed27745b2b762b1674a9f06976ca8bb5c943fe227a49bdcb51ddaba6cef31c1"
CRON_FIXTURE=r'''import json,sys,threading,os
from pathlib import Path
src=Path(sys.argv[1]); data=src.read_bytes()
from concurrent.futures import ThreadPoolExecutor

def deny(event,args):
    if event.startswith(('socket.','subprocess.','sqlite3.')) or event in ('os.system','os.fork','os.posix_spawn','os.exec','os.rename','os.remove','os.mkdir'):
        raise PermissionError('offline_fixture')
    if event=='open' and len(args)>2 and isinstance(args[2],int):
        if args[2]&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND):raise PermissionError('write_fixture')
sys.addaudithook(deny)
ns={'__name__':'msw_cron_fixture'};exec(compile(data,'cronalytics','exec'),ns)
class C:
    def __init__(self):self.h={};self.c={}
    def register_hook(self,n,f):self.h[n]=f
    def register_command(self,n,f,**kw):self.c[n]=f
c=C();ns['register'](c)
assert list(c.h)==['on_session_end'] and list(c.c)==['cronalytics']
h=c.h['on_session_end'];cmd=c.c['cronalytics']
assert json.loads(cmd())['cron_end_events']==0
h(platform='web',completed=True,session_id='PRIVATE_FIXTURE')
assert json.loads(cmd())['cron_end_events']==0
h(platform='cron',completed=True,session_id='PRIVATE_FIXTURE',model='PRIVATE_FIXTURE')
h(platform='cron',completed=False)
h(platform='cron',completed=True,interrupted=True)
h(platform='cron',completed='yes')
x=json.loads(cmd('refresh'))
assert [x[k] for k in ('cron_end_events','completed','not_completed','interrupted','unknown')]==[4,1,1,1,1]
assert 'PRIVATE_FIXTURE' not in cmd() and x['billing']=='not_measured' and x['persistence'] is False
with ThreadPoolExecutor(max_workers=8) as pool:list(pool.map(lambda i:h(platform='cron',completed=True),range(1000)))
x=json.loads(cmd());assert x['cron_end_events']==1004 and x['completed']==1001
assert x['cron_end_events']==sum(x[k] for k in ('completed','not_completed','interrupted','unknown'))
print('MSWCRONALYTICS_FIXTURE_OK 8/8')
'''
CRON_FIXTURE_SHA="3987b43dfddafdd9cb66c3c9e1f1b2416412247b5a0c8ad51d3465fb87312616"

def cron_note(event,**details):
    print('MSWCRONALYTICS',event,json.dumps(details,sort_keys=True,separators=(',',':'))[:900],flush=True)

def activate_cronalytics():
    if os.getenv('RENDER_SERVICE_ID')!=SERVICE:return
    os.umask(0o077)
    if not pdir(HOME) or not pdir(BASE) or not VENV.is_file():return cron_note('HOLD',reason='paths')
    CRON_STATE.mkdir(mode=0o700,exist_ok=True)
    if not pdir(CRON_STATE) or CRON_STATE.stat().st_uid!=os.geteuid() or CRON_STATE.stat().st_mode&0o077:return cron_note('HOLD',reason='state_path')
    with os.fdopen(os.open(CRON_STATE/'lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600),'w') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if (CRON_STATE/'receipt.json').exists():return cron_note('DONE',reason='existing_receipt')
        _activate_cronalytics_locked()

def _activate_cronalytics_locked():
    import copy
    from hermes_yaml import safe_load,roundtrip_yaml
    from tools.plugin_guard import scan_plugin,PLUGIN_SCANNER_VERSION
    from pm.plugins_state import read_home_selection
    name='cronalytics';plugins=HOME/'plugins';config=HOME/'config.yaml';metadata=plugins/'.install-metadata.json';dest=plugins/name
    original=safe_bytes(config);metaraw=safe_bytes(metadata)
    initial=safe_load(original);plugs=initial['plugins'];meta=json.loads(metaraw.decode('utf-8-sig'))
    if re.search(rb'(?im)^\s*scan_on_install:\s*(false|no|off|0)\b',original):return cron_note('HOLD',reason='scanner_disabled')
    enabled=list(plugs.get('enabled') or []);entries=plugs.get('entries') or {}
    for alias in (name,):
        if alias in enabled or alias in entries or alias in meta or alias in (plugs.get('disabled') or []) or alias in (plugs.get('disabled_by_update') or []) or os.path.lexists(plugins/alias):return cron_note('HOLD',reason='existing_or_owner_setting',name=alias)
    for other in plugins.iterdir():
        if not pdir(other):continue
        for mp in (other/'plugin.yaml',other/'plugin.json'):
            if not mp.is_file():continue
            manifest=safe_load(safe_bytes(mp))
            if not isinstance(manifest,dict):continue
            if manifest.get('name') in (name,) or any(name in (manifest.get(k) or []) for k in ('commands','provides_commands')):return cron_note('HOLD',reason='manifest_collision')
    src=ATLAS/'profiles'/'atlas'/'plugins'/name
    if not pdir(src):return cron_note('HOLD',reason='source_missing')
    receipts=[json.loads(line) for line in safe_bytes(ATLAS/'receipts.jsonl').decode().splitlines() if line.strip()]
    if not any(x.get('plugin')==name and x.get('status')=='VERIFIED' and x.get('revision')==CRON_REV for x in receipts):return cron_note('HOLD',reason='receipt_mismatch')
    rec=json.loads(safe_bytes(src.parent/'.install-metadata.json').decode('utf-8-sig')).get(name,{})
    if rec.get('revision')!=CRON_REV or rec.get('pinned') is not True or rec.get('allow_removed'):return cron_note('HOLD',reason='source_pin_mismatch')
    inputs={}
    for filename,pin in CRON_PINS.items():
        source_file=src/filename
        if source_file.resolve()!=source_file:return cron_note('HOLD',reason='source_path',file=filename)
        data=safe_bytes(source_file)
        if inbox_blob(data)!=pin:return cron_note('HOLD',reason='blob_mismatch',file=filename)
        inputs[filename]=data
    if scan_plugin(src).verdict!='safe':return cron_note('HOLD',reason='upstream_scanner')
    if hashlib.sha256(CRON_FIXTURE.encode()).hexdigest()!=CRON_FIXTURE_SHA:return cron_note('HOLD',reason='fixture_pin')
    if hashlib.sha256(CRON_CODE.encode()).hexdigest()!=CRON_CODE_SHA:return cron_note('HOLD',reason='local_code_pin')
    manifest=safe_load(inputs['plugin.yaml'])
    if manifest.get('name')!=name or str(manifest.get('version'))!='1.1.0 (2026052601)':return cron_note('HOLD',reason='manifest')
    # Only the reviewed, network-free local implementation is installed. No upstream auto-exec or UI assets.
    manifest.update(version='1.1.0+msw.1',description='MSW aggregate cron completion events; process memory only; no database, backfill or billing.',hooks=['on_session_end'],commands=[name],license='MIT')
    if 'provides_hooks' in manifest:manifest['provides_hooks']=['on_session_end']
    work=Path(tempfile.mkdtemp(prefix='batch-',dir=CRON_STATE));stage=work/name;stage.mkdir(mode=0o700)
    (stage/'plugin.yaml').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    (stage/'__init__.py').write_text(CRON_CODE)
    (stage/'LICENSE').write_bytes(inputs['LICENSE'])
    compile(CRON_CODE,'cronalytics','exec')
    verdict=scan_plugin(stage)
    if verdict.verdict!='safe':return cron_note('HOLD',reason='local_scanner_'+verdict.verdict)
    stagehash=digest_folder(stage);localrec=dict(rec)
    localrec.update(msw_local_variant='cronalytics-local-counts-v1',msw_upstream_revision=CRON_REV,msw_tree_sha256=stagehash)
    loaded,why,count=test(name,stage,localrec)
    if not loaded or count<2:return cron_note('HOLD',reason='isolated_registration',registered=count,detail=str(why)[:120])
    env=dict(PATH=str(VENV.parent)+':/usr/local/bin:/usr/bin:/bin',HOME=str(work),HERMES_HOME=str(work),PYTHONDONTWRITEBYTECODE='1',HERMES_ENABLE_PROJECT_PLUGINS='0',NO_COLOR='1',LANG='C.UTF-8')
    probe=subprocess.run([str(VENV),'-I','-B','-u','-c',CRON_FIXTURE,str(stage/'__init__.py')],cwd=work,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=27)
    if probe.returncode!=0 or b'MSWCRONALYTICS_FIXTURE_OK' not in probe.stdout:return cron_note('HOLD',reason='offline_fixture',returncode=probe.returncode)
    if digest_folder(stage)!=stagehash or config.read_bytes()!=original or metadata.read_bytes()!=metaraw or os.path.lexists(dest):return cron_note('HOLD',reason='concurrent_change')
    target=roundtrip_yaml().load(original.decode('utf-8-sig'));expected=copy.deepcopy(initial)
    for obj in (target,expected):
        obj['plugins']['enabled']=enabled+[name]
        if obj['plugins'].get('entries') is None:obj['plugins']['entries']={}
        obj['plugins']['entries'][name]={'granted_capabilities':[],'allow_tool_override':False}
    buf=io.StringIO();roundtrip_yaml().dump(target,buf);new=buf.getvalue().encode()
    if safe_load(new)!=expected:return cron_note('HOLD',reason='config_roundtrip')
    new_meta=dict(meta);new_meta[name]=localrec;new_meta_bytes=json.dumps(new_meta,ensure_ascii=False,sort_keys=True).encode()
    (work/'config.before').write_bytes(original);(work/'metadata.before').write_bytes(metaraw)
    cron_note('TEST_PASS',source_files=len(inputs),registered=count,fixture='cron_counts_only_no_network',scanner=PLUGIN_SCANNER_VERSION)
    installed=False
    try:
        if config.read_bytes()!=original or metadata.read_bytes()!=metaraw or os.path.lexists(dest):raise ValueError('concurrent_change')
        os.rename(stage,dest);installed=True
        atomic(metadata,new_meta_bytes,metaraw);atomic(config,new,original)
        selection=read_home_selection(HOME).get('plugins',{})
        if name not in (selection.get('enabled') or []) or safe_load(config.read_bytes())!=expected or json.loads(metadata.read_text())!=new_meta or digest_folder(dest)!=stagehash:raise ValueError('readback')
        receipt={'name':name,'version':'1.1.0+msw.1','state':'configured_enabled','upstream_revision':CRON_REV,'tree_sha256':stagehash,'registered':count,'fixture':'cron_counts_only_no_network','readback':'OK'}
        with (CRON_STATE/'receipt.json').open('x') as f:json.dump(receipt,f,sort_keys=True)
    except Exception as exc:
        try:
            if config.read_bytes()==new:atomic(config,original,new)
            if config.read_bytes()==original and metadata.read_bytes()==new_meta_bytes:atomic(metadata,metaraw,new_meta_bytes)
            if installed and config.read_bytes()==original and metadata.read_bytes()==metaraw and digest_folder(dest)==stagehash:os.rename(dest,work/'rolled_back_cronalytics')
            cron_note('ROLLBACK',reason=type(exc).__name__,config_restored=config.read_bytes()==original,metadata_restored=metadata.read_bytes()==metaraw)
        except Exception as e:cron_note('HOLD',reason='rollback_requires_review',detail=type(e).__name__)
        return
    cron_note('PRODUCTION_ENABLED',name=name,version='1.1.0+msw.1',registered=count,readback='OK',mode='cron_events_only',other_settings_preserved=True)

if __name__=="__main__":
    try:activate_cronalytics()
    except Exception as exc:cron_note('STOP',reason=type(exc).__name__)


# Hermes Security: deliberately limited MSW text-only signal review.
SEC_STATE=BASE/"msw-atlas-hermes-security-20261214-r1"
SEC_REV="f814c83d070944b376f16b20379867d64cef3d4b"
SEC_PINS={
    "plugin.yaml":"da982815ad857bbbe3a5b224fca0b29d4fd66ee3",
    "__init__.py":"67d60c56b99afc690b45a9271cbf653923830373",
    "LICENSE":"4606e72e042564097e8780d66c1d4dcb611869bd",
    "NOTICE":"6a5f1cd06c66f6cf88eea2f70ed6d33c64acc8e3",
    "THIRD_PARTY_NOTICES.md":"1702147b44bfdeb9229d720150755b2df227c331",
    "hermes_security/canonical.py":"b20a09880e61779fea8d1b49c0aa0c2e65cdb0de",
    "hermes_security/target/redact.py":"6a2cdc10a8d18ffe0befe89228bba3513ab2672f",
    "hermes_security/target/signals.py":"f02b848776a8931586b021ecb99c96f1a7b226c8",
}
SEC_CODE=r'''"""MSW limited text-only adaptation of Hermes Security 0.1.6 (Apache-2.0).
Does not scan files, run code, continue sessions, call providers or send data.
"""
import json
from collections import Counter
from .hermes_security.target.redact import redact_secrets
from .hermes_security.target.signals import profile

NAME = 'msw_security_review_text'
SCHEMA = {'name': NAME, 'description': 'Static review hints for a short synthetic or already sanitized source snippet; no execution or file access. Not a complete audit.', 'parameters': {'type': 'object', 'properties': {'text': {'type': 'string', 'maxLength': 16000, 'description': 'Synthetic or already sanitized source text only; never credentials or client data.'}}, 'required': ['text'], 'additionalProperties': False}}


def review(args, **_):
    if type(args) is not dict or set(args) != {'text'} or type(args['text']) is not str or len(args['text']) > 16000:
        return json.dumps({'ok': False, 'error': 'invalid_text'})
    try:
        source = args['text']
        if len(source.encode('utf-8')) > 32000:
            return json.dumps({'ok': False, 'error': 'text_too_large'})
        safe, records = redact_secrets(source)
        hints, hits = profile(safe.encode('utf-8'))
        return json.dumps({'ok': True, 'scope': 'text_only_static_hints', 'signals': hints, 'signal_matches': hits, 'potential_secret_types': dict(Counter(x['type'] for x in records)), 'complete_audit': False, 'execution': False, 'network': False}, sort_keys=True)
    except Exception:
        return json.dumps({'ok': False, 'error': 'static_review_failed'})


def register(ctx):
    ctx.register_tool(name=NAME, toolset='msw_security', schema=SCHEMA, handler=review)
'''
SEC_CODE_SHA="6318e0f7ae971bf34ec09fee4ab032736331182757a4857ae152542c4e4de502"
SEC_FIXTURE=r'''import hashlib,importlib.util,json,math,os,re,sys
from collections import Counter
from itertools import islice
from pathlib import Path
src=Path(sys.argv[1]).resolve()

def deny(event,args):
    if event.startswith(('socket.','subprocess.','sqlite3.')) or event in ('os.system','os.fork','os.posix_spawn','os.exec','os.rename','os.remove','os.mkdir'):
        raise PermissionError('offline_fixture')
    if event=='open' and len(args)>2 and isinstance(args[2],int):
        if args[2]&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND):raise PermissionError('write_fixture')
        if isinstance(args[0],str) and args[0].startswith('/var/data/msw-hermes/home/'):raise PermissionError('production_home')
sys.addaudithook(deny)
spec=importlib.util.spec_from_file_location('msw_security_fixture',src/'__init__.py',submodule_search_locations=[str(src)])
m=importlib.util.module_from_spec(spec);sys.modules[spec.name]=m;spec.loader.exec_module(m)
class C:
    def register_tool(self,**kwargs):self.tool=kwargs
c=C();m.register(c)
assert c.tool['name']=='msw_security_review_text'
f=c.tool['handler']
def call(a):return json.loads(f(a))
assert call({'text':''})['ok']
assert 'exec' in call({'text':'eval(variable)'})['signals']
assert 'sql' in call({'text':'cursor.execute(query)'})['signals']
assert 'outbound' in call({'text':'requests.get(url)'})['signals']
sample='ghp_'+'aB7'*12
r=call({'text':sample})
assert r['potential_secret_types'].get('github-token')==1 and sample not in json.dumps(r) and 'fingerprint' not in json.dumps(r)
assert not call({'text':'a'*16001})['ok']
assert call({'text':'😀'*16000})['error']=='text_too_large'
assert not call({'text':'a','path':'/var/data'})['ok']
assert not call({'text':'a'})['complete_audit']
print('MSWSECURITY_FIXTURE_OK 10/10')
'''

def security_note(event,**details):
    print("MSWSECURITY",event,json.dumps(details,sort_keys=True,separators=(",",":"))[:900],flush=True)

def activate_security():
    if os.getenv("RENDER_SERVICE_ID")!=SERVICE:return
    os.umask(0o077)
    if not pdir(HOME) or not pdir(BASE) or not VENV.is_file():return security_note("HOLD",reason="paths")
    SEC_STATE.mkdir(mode=0o700,exist_ok=True)
    if not pdir(SEC_STATE) or SEC_STATE.stat().st_uid!=os.geteuid() or SEC_STATE.stat().st_mode&0o077:return security_note("HOLD",reason="state_path")
    with os.fdopen(os.open(SEC_STATE/"lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600),"w") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if (SEC_STATE/"receipt.json").exists():return security_note("DONE",reason="existing_receipt")
        _activate_security_locked()

def _activate_security_locked():
    import copy
    from hermes_yaml import safe_load,roundtrip_yaml
    from tools.plugin_guard import scan_plugin,PLUGIN_SCANNER_VERSION
    from pm.plugins_state import read_home_selection
    name="hermes-security";tool="msw_security_review_text"
    plugins=HOME/"plugins";config=HOME/"config.yaml";metadata=plugins/".install-metadata.json";dest=plugins/name
    original=safe_bytes(config);metaraw=safe_bytes(metadata)
    initial=safe_load(original);plugs=initial["plugins"];meta=json.loads(metaraw.decode("utf-8-sig"))
    if re.search(rb"(?im)^\s*scan_on_install:\s*(false|no|off|0)\b",original):return security_note("HOLD",reason="scanner_disabled")
    enabled=list(plugs.get("enabled") or []);entries=plugs.get("entries") or {}
    if name in enabled or name in entries or name in meta or name in (plugs.get("disabled") or []) or name in (plugs.get("disabled_by_update") or []) or os.path.lexists(dest):return security_note("HOLD",reason="existing_or_owner_setting")
    for other in plugins.iterdir():
        if not pdir(other):continue
        for mp in (other/"plugin.yaml",other/"plugin.json"):
            if not mp.is_file():continue
            manifest=safe_load(safe_bytes(mp))
            if isinstance(manifest,dict) and (manifest.get("name")==name or tool in (manifest.get("provides_tools") or [])):return security_note("HOLD",reason="manifest_collision")
    src=ATLAS/"profiles"/"atlas"/"plugins"/name
    if not pdir(src):return security_note("HOLD",reason="source_missing")
    receipts=[json.loads(line) for line in safe_bytes(ATLAS/"receipts.jsonl").decode().splitlines() if line.strip()]
    if not any(x.get("plugin")==name and x.get("status")=="VERIFIED" and x.get("revision")==SEC_REV for x in receipts):return security_note("HOLD",reason="receipt_mismatch")
    rec=json.loads(safe_bytes(src.parent/".install-metadata.json").decode("utf-8-sig")).get(name,{})
    if rec.get("revision")!=SEC_REV or rec.get("pinned") is not True or rec.get("allow_removed"):return security_note("HOLD",reason="source_pin_mismatch")
    inputs={}
    for filename,pin in SEC_PINS.items():
        p=src/filename
        if p.resolve()!=p:return security_note("HOLD",reason="source_path",file=filename)
        data=safe_bytes(p)
        if inbox_blob(data)!=pin:return security_note("HOLD",reason="blob_mismatch",file=filename)
        inputs[filename]=data
    if scan_plugin(src).verdict!="safe":return security_note("HOLD",reason="upstream_scanner")
    if hashlib.sha256(SEC_CODE.encode()).hexdigest()!=SEC_CODE_SHA:return security_note("HOLD",reason="local_code_pin")
    upstream=safe_load(inputs["plugin.yaml"])
    if upstream.get("name")!=name or str(upstream.get("version"))!="0.1.6" or upstream.get("license")!="Apache-2.0":return security_note("HOLD",reason="manifest")
    manifest={"name":name,"label":"MSW Security – text signals only","version":"0.1.6+msw.1","description":"Static signals in supplied synthetic or sanitized text only. No repository scan, network, execution or auto-continue.","author":upstream.get("author"),"license":"Apache-2.0","kind":"standalone","manifest_version":1,"requires_hermes":upstream.get("requires_hermes"),"provides_tools":[tool],"provides_hooks":[],"capabilities":[]}
    work=Path(tempfile.mkdtemp(prefix="batch-",dir=SEC_STATE));stage=work/name;stage.mkdir(mode=0o700)
    (stage/"plugin.yaml").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n")
    (stage/"__init__.py").write_text(SEC_CODE)
    for filename in ("LICENSE","NOTICE","THIRD_PARTY_NOTICES.md"):
        (stage/filename).write_bytes(inputs[filename])
    package=stage/"hermes_security";target_package=package/"target";target_package.mkdir(parents=True)
    (package/"__init__.py").write_text('"""MSW text-only package; upstream service intentionally omitted."""\n')
    (target_package/"__init__.py").write_text('"""MSW selected pure text modules only."""\n')
    (package/"canonical.py").write_text('"""MSW: reduced upstream canonical helpers to a memory-only hash; all filesystem functions omitted."""\nimport hashlib\ndef secret_fingerprint(value):\n    return "sha256:"+hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]\n')
    for filename in ("hermes_security/target/redact.py","hermes_security/target/signals.py"):
        (stage/filename).write_bytes(inputs[filename])
    (stage/"MSW_MODIFICATIONS.md").write_text("Limited adaptation of Hermes Security 0.1.6. Preserved original text redaction and signal detection. Replaced entry point and package initializers; reduced canonical helper. Omitted all other upstream functionality and automatic hooks. Original authors and Apache-2.0 notices retained.\n")
    for p in stage.rglob("*.py"):compile(p.read_bytes(),p.name,"exec")
    verdict=scan_plugin(stage)
    if verdict.verdict!="safe":return security_note("HOLD",reason="local_scanner_"+verdict.verdict)
    stagehash=digest_folder(stage);localrec=dict(rec)
    localrec.update(msw_local_variant="hermes-security-text-signals-v1",msw_upstream_revision=SEC_REV,msw_tree_sha256=stagehash)
    loaded,why,count=test(name,stage,localrec)
    if not loaded or count!=1:return security_note("HOLD",reason="isolated_registration",registered=count,detail=str(why)[:120])
    env=dict(PATH=str(VENV.parent)+":/usr/local/bin:/usr/bin:/bin",HOME=str(work),HERMES_HOME=str(work),PYTHONDONTWRITEBYTECODE="1",HERMES_ENABLE_PROJECT_PLUGINS="0",NO_COLOR="1",LANG="C.UTF-8")
    probe=subprocess.run([str(VENV),"-I","-B","-u","-c",SEC_FIXTURE,str(stage)],cwd=work,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=27)
    if probe.returncode!=0 or b"MSWSECURITY_FIXTURE_OK 10/10" not in probe.stdout:return security_note("HOLD",reason="offline_fixture",returncode=probe.returncode)
    if digest_folder(stage)!=stagehash or config.read_bytes()!=original or metadata.read_bytes()!=metaraw or os.path.lexists(dest):return security_note("HOLD",reason="concurrent_change")
    target=roundtrip_yaml().load(original.decode("utf-8-sig"));expected=copy.deepcopy(initial)
    for obj in (target,expected):
        obj["plugins"]["enabled"]=enabled+[name]
        if obj["plugins"].get("entries") is None:obj["plugins"]["entries"]={}
        obj["plugins"]["entries"][name]={"granted_capabilities":[],"allow_tool_override":False}
    buf=io.StringIO();roundtrip_yaml().dump(target,buf);new=buf.getvalue().encode()
    if safe_load(new)!=expected:return security_note("HOLD",reason="config_roundtrip")
    new_meta=dict(meta);new_meta[name]=localrec;new_meta_bytes=json.dumps(new_meta,ensure_ascii=False,sort_keys=True).encode()
    (work/"config.before").write_bytes(original);(work/"metadata.before").write_bytes(metaraw)
    security_note("TEST_PASS",source_files=len(inputs),registered=count,fixture="text_only_10_of_10",scanner=PLUGIN_SCANNER_VERSION)
    installed=False
    try:
        if config.read_bytes()!=original or metadata.read_bytes()!=metaraw or os.path.lexists(dest):raise ValueError("concurrent_change")
        os.rename(stage,dest);installed=True
        atomic(metadata,new_meta_bytes,metaraw);atomic(config,new,original)
        selection=read_home_selection(HOME).get("plugins",{})
        if name not in (selection.get("enabled") or []) or safe_load(config.read_bytes())!=expected or json.loads(metadata.read_text())!=new_meta or digest_folder(dest)!=stagehash:raise ValueError("readback")
        receipt={"name":name,"version":"0.1.6+msw.1","state":"configured_enabled","upstream_revision":SEC_REV,"tree_sha256":stagehash,"registered":count,"fixture":"text_only_10_of_10","readback":"OK"}
        with (SEC_STATE/"receipt.json").open("x") as f:json.dump(receipt,f,sort_keys=True)
    except Exception as exc:
        try:
            if config.read_bytes()==new:atomic(config,original,new)
            if config.read_bytes()==original and metadata.read_bytes()==new_meta_bytes:atomic(metadata,metaraw,new_meta_bytes)
            if installed and config.read_bytes()==original and metadata.read_bytes()==metaraw and digest_folder(dest)==stagehash:os.rename(dest,work/"rolled_back_hermes_security")
            security_note("ROLLBACK",reason=type(exc).__name__,config_restored=config.read_bytes()==original,metadata_restored=metadata.read_bytes()==metaraw)
        except Exception as e:security_note("HOLD",reason="rollback_requires_review",detail=type(e).__name__)
        return
    security_note("PRODUCTION_ENABLED",name=name,version="0.1.6+msw.1",registered=count,readback="OK",mode="text_signals_only",other_settings_preserved=True)

if __name__=="__main__":
    try:activate_security()
    except Exception as exc:security_note("STOP",reason=type(exc).__name__)


# MSW Atlas: retain upstream model-map/profile providers; routing edits only in operator CLI.
ADV_STATE=BASE/"msw-atlas-advanced-delegation-20261214-r1"
ADV_REV="a2cd37a61a887b9f82125be046bb7e096e349610"
ADV_PINS={
    "plugin.yaml":"ecaa443be028e18284bbeee3bfa097de2e091473",
    "__init__.py":"ceb2af15db46caf064b4dd362d1742e5cdd71e96",
    "model_map.py":"99debac9fbc37b536af874ef137ba27241062154",
    "profile_routes.py":"937f384d10341db4cc1a10b2b1a2b8a5b9db9ad8",
    "cli.py":"766527daeb279e11f784b398e0d9618624fdba34",
    "store.py":"e2e5c747a325930f7bf6ddd8087b28e555f25d0c",
    "LICENSE":"5700b997827973cb0eb6d84a2782bb08a5872434",
}
ADV_ENTRY=r'''"""MSW adaptation of MIT-licensed Advanced Delegation (Nous Research).
Original providers and operator CLI. In-chat status only, no automatic switching.
"""
import json

def register(ctx):
    from .model_map import ModelMapDelegationProvider
    from .profile_routes import ProfilesDelegationProvider
    from . import cli, store

    ctx.register_delegation_provider(ModelMapDelegationProvider())
    ctx.register_delegation_provider(ProfilesDelegationProvider())

    def status(raw_args=""):
        section=store.delegation_section()
        mode=store.current_mode(section)
        return json.dumps({"backend":mode if mode in ("default","model_map","profile_routes") else "other",
            "model_routes":len(store.routes(section)),
            "profile_routes":len(store.listed_profiles(section)),
            "operator_configuration_required":True},sort_keys=True)

    ctx.register_command("msw-delegation",status,
        description="Read-only route counts; no route changes.",args_hint="")
    ctx.register_cli_command(name="delegation",help="Delegation modes (operator console)",
        setup_fn=cli.setup_parser,handler_fn=cli.handle,
        description="Configure approved subagent routes from the local operator console.")
'''
ADV_FIXTURE=r'''import json,os,sys,shutil
from pathlib import Path
from hermes_cli.plugins import PluginManager
from hermes_cli.plugins_discovery import gate_manifest
from hermes_cli.plugins_loader import _resolve_plugin_load_timeout
from agent.delegation_registry import _registry
_resolve_plugin_load_timeout()
def deny(event,args):
    if event.startswith(("socket.","subprocess.")) or event in ("os.system","os.fork","os.posix_spawn","os.exec"):
        raise PermissionError("offline")
    if event=="open" and len(args)>2 and isinstance(args[0],str) and args[0].startswith("/var/data/msw-hermes/home/"):
        rel=Path(args[0][len("/var/data/msw-hermes/home/"):]).parts
        flags=args[2] if isinstance(args[2],int) else 0
        mode=args[1] if len(args)>1 else None
        readonly=mode in (None,"r","rb") and not flags&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND)
        if readonly and len(rel)>=4 and rel[0]=="tools" and (rel[1]=="python" or rel[1].startswith("python-3.14.9")) and ".." not in rel and not set(rel)&{".ssh",".aws","vault","secrets"} and Path(args[0]).suffix in (".py",".pyc",".so",".pth",".json",".pyi"):
            return
        raise PermissionError("production_home")
sys.addaudithook(deny)
manager=PluginManager()
name="advanced-delegation"
rows=manager._scan_directory(Path.cwd()/"plugins",source="user")
manifest=next(m for m in rows if m.name==name)
assert gate_manifest(manifest,set(),{name}).action=="load"
manager._load_plugin(manifest)
row=next(r for r in manager.list_plugins() if r.get("name")==name)
assert row.get("enabled") and not row.get("error")
a=_registry.get_provider("model_map");b=_registry.get_provider("profile_routes")
assert a is not None and b is not None
assert a.task_parameters({})=={} and b.task_parameters({})=={}
assert a.route_task({}, {})=={} and b.route_task({}, {})=={}
cfg={"backends":{"model_map":{"options":[{"name":"fixture","description":"synthetic","provider":"fixture_provider","model":"fixture_model"}]},"profile_routes":{"profiles":[{"name":"fixture_profile","description":"synthetic"}]}}}
assert a.task_parameters(cfg)["option"]["enum"]==["fixture"]
assert b.task_parameters(cfg)["profile"]["enum"]==["fixture_profile"]
assert a.route_task({"option":"fixture"},cfg)["model"]=="fixture_model"
assert b.route_task({"profile":"fixture_profile"},cfg)["profile"]=="fixture_profile"
print("MSWADV_FIXTURE_OK 2")
'''
def adv_note(event,**details):
    print("MSWADVDELEGATION",event,json.dumps(details,sort_keys=True,separators=(",",":"))[:900],flush=True)

def activate_advanced_delegation():
    if os.getenv("RENDER_SERVICE_ID")!=SERVICE:return
    os.umask(0o077)
    if not pdir(HOME) or not pdir(BASE) or not VENV.is_file():return adv_note("HOLD",reason="paths")
    ADV_STATE.mkdir(mode=0o700,exist_ok=True)
    if not pdir(ADV_STATE) or ADV_STATE.stat().st_uid!=os.geteuid() or ADV_STATE.stat().st_mode&0o077:return adv_note("HOLD",reason="state_path")
    with os.fdopen(os.open(ADV_STATE/"lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600),"w") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if (ADV_STATE/"receipt.json").exists():return adv_note("DONE",reason="existing_receipt")
        _activate_advanced_locked()

def _activate_advanced_locked():
    import copy
    from hermes_yaml import safe_load,roundtrip_yaml
    from tools.plugin_guard import scan_plugin,PLUGIN_SCANNER_VERSION
    from pm.plugins_state import read_home_selection
    name="advanced-delegation";plugins=HOME/"plugins";config=HOME/"config.yaml";metadata=plugins/".install-metadata.json";dest=plugins/name
    original=safe_bytes(config);metaraw=safe_bytes(metadata)
    initial=safe_load(original);plugs=initial["plugins"];meta=json.loads(metaraw.decode("utf-8-sig"))
    if re.search(rb"(?im)^\s*scan_on_install:\s*(false|no|off|0)\b",original):return adv_note("HOLD",reason="scanner_disabled")
    enabled=list(plugs.get("enabled") or []);entries=plugs.get("entries") or {}
    if name in enabled or name in entries or name in meta or name in (plugs.get("disabled") or []) or name in (plugs.get("disabled_by_update") or []) or os.path.lexists(dest):return adv_note("HOLD",reason="existing_or_owner_setting")
    delegation=initial.get("delegation") or {}
    if not isinstance(delegation,dict) or delegation.get("backend") not in (None,"","default"):return adv_note("HOLD",reason="nondefault_backend")
    backends=delegation.get("backends") or {}
    if not isinstance(backends,dict) or any(backends.get(k) for k in ("model_map","profile_routes")):return adv_note("HOLD",reason="existing_routes_require_review")
    for other in plugins.iterdir():
        if not pdir(other):continue
        for mp in (other/"plugin.yaml",other/"plugin.json"):
            if not mp.is_file():continue
            manifest=safe_load(safe_bytes(mp))
            if not isinstance(manifest,dict):continue
            if manifest.get("name")==name or any("msw-delegation" in (manifest.get(k) or []) or "delegation" in (manifest.get(k) or []) for k in ("commands","provides_commands")):return adv_note("HOLD",reason="command_collision")
            if set(manifest.get("provides_delegation_providers") or [])&{"model_map","profile_routes"}:return adv_note("HOLD",reason="provider_collision")
    src=ATLAS/"profiles"/"atlas"/"plugins"/name
    if not pdir(src):return adv_note("HOLD",reason="source_missing")
    receipts=[json.loads(line) for line in safe_bytes(ATLAS/"receipts.jsonl").decode().splitlines() if line.strip()]
    if not any(x.get("plugin")==name and x.get("status")=="VERIFIED" and x.get("revision")==ADV_REV for x in receipts):return adv_note("HOLD",reason="receipt_mismatch")
    rec=json.loads(safe_bytes(src.parent/".install-metadata.json").decode("utf-8-sig")).get(name,{})
    if rec.get("revision")!=ADV_REV or rec.get("pinned") is not True or rec.get("allow_removed"):return adv_note("HOLD",reason="source_pin_mismatch")
    inputs={}
    for filename,pin in ADV_PINS.items():
        p=src/filename
        if p.resolve()!=p:return adv_note("HOLD",reason="source_path",file=filename)
        data=safe_bytes(p)
        if inbox_blob(data)!=pin:return adv_note("HOLD",reason="blob_mismatch",file=filename)
        inputs[filename]=data
    upstream=scan_plugin(src)
    if upstream.verdict!="safe":return adv_note("HOLD",reason="upstream_scanner_"+upstream.verdict)
    manifest=safe_load(inputs["plugin.yaml"])
    if manifest.get("name")!=name or str(manifest.get("version"))!="1.2.1":return adv_note("HOLD",reason="manifest")
    if manifest.get("provides_hooks") or manifest.get("requires_env") or manifest.get("python_dependencies"):return adv_note("HOLD",reason="unexpected_manifest")
    manifest.update(version="1.2.1+msw.1",description="Original model-map/profile delegation providers; operator CLI for routing changes. Existing route preserved.",license="MIT")
    work=Path(tempfile.mkdtemp(prefix="batch-",dir=ADV_STATE));stage=work/name;stage.mkdir(mode=0o700)
    for filename,data in inputs.items():
        if filename=="__init__.py":data=ADV_ENTRY.encode()
        elif filename=="plugin.yaml":data=(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n").encode()
        if filename.endswith(".py"):compile(data,filename,"exec")
        (stage/filename).write_bytes(data)
    local=scan_plugin(stage)
    if local.verdict!="safe":return adv_note("HOLD",reason="local_scanner_"+local.verdict)
    stagehash=digest_folder(stage);localrec=dict(rec)
    localrec.update(msw_local_variant="advanced-delegation-operator-routes-v1",msw_upstream_revision=ADV_REV,msw_tree_sha256=stagehash)
    loaded,why,count=test(name,stage,localrec)
    if not loaded or count<1:return adv_note("HOLD",reason="isolated_registration",registered=count,detail=str(why)[:120])
    fixture=work/"fixture";fixture.mkdir(mode=0o700);(fixture/"plugins").mkdir();(fixture/"bundled").mkdir()
    shutil.copytree(stage,fixture/"plugins"/name)
    (fixture/"plugins"/".install-metadata.json").write_text(json.dumps({name:localrec}))
    (fixture/"config.yaml").write_text("plugins:\n  enabled:\n    - advanced-delegation\n  disabled: []\n  auto_update_check_hours: 0\n")
    env=dict(PATH=str(VENV.parent)+":/usr/local/bin:/usr/bin:/bin",HOME=str(fixture),HERMES_HOME=str(fixture),HERMES_BUNDLED_PLUGINS=str(fixture/"bundled"),PYTHONDONTWRITEBYTECODE="1",PYTHONNOUSERSITE="1",HERMES_ENABLE_PROJECT_PLUGINS="0",NO_COLOR="1",LANG="C.UTF-8")
    probe=subprocess.run([str(VENV),"-I","-B","-u","-c",ADV_FIXTURE],cwd=fixture,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=27)
    if probe.returncode!=0 or b"MSWADV_FIXTURE_OK 2" not in probe.stdout:return adv_note("HOLD",reason="offline_provider_fixture",returncode=probe.returncode)
    if digest_folder(stage)!=stagehash or config.read_bytes()!=original or metadata.read_bytes()!=metaraw or os.path.lexists(dest):return adv_note("HOLD",reason="concurrent_change")
    target=roundtrip_yaml().load(original.decode("utf-8-sig"));expected=copy.deepcopy(initial)
    for obj in (target,expected):
        obj["plugins"]["enabled"]=enabled+[name]
        if obj["plugins"].get("entries") is None:obj["plugins"]["entries"]={}
        obj["plugins"]["entries"][name]={"granted_capabilities":[],"allow_tool_override":False}
    buf=io.StringIO();roundtrip_yaml().dump(target,buf);new=buf.getvalue().encode()
    if safe_load(new)!=expected:return adv_note("HOLD",reason="config_roundtrip")
    new_meta=dict(meta);new_meta[name]=localrec;new_meta_bytes=json.dumps(new_meta,ensure_ascii=False,sort_keys=True).encode()
    (work/"config.before").write_bytes(original);(work/"metadata.before").write_bytes(metaraw)
    adv_note("TEST_PASS",source_files=len(inputs),registered=count,providers=2,fixture="synthetic_route_resolution",scanner=PLUGIN_SCANNER_VERSION)
    installed=False
    try:
        if config.read_bytes()!=original or metadata.read_bytes()!=metaraw or os.path.lexists(dest):raise ValueError("concurrent_change")
        os.rename(stage,dest);installed=True
        atomic(metadata,new_meta_bytes,metaraw);atomic(config,new,original)
        selection=read_home_selection(HOME).get("plugins",{})
        if name not in (selection.get("enabled") or []) or safe_load(config.read_bytes())!=expected or json.loads(metadata.read_text())!=new_meta or digest_folder(dest)!=stagehash:raise ValueError("readback")
        receipt={"name":name,"version":"1.2.1+msw.1","state":"configured_enabled","upstream_revision":ADV_REV,"tree_sha256":stagehash,"registered":count,"providers":2,"fixture":"synthetic_route_resolution","readback":"OK","backend_preserved":True}
        with (ADV_STATE/"receipt.json").open("x") as f:json.dump(receipt,f,sort_keys=True)
    except Exception as exc:
        try:
            if config.read_bytes()==new:atomic(config,original,new)
            if config.read_bytes()==original and metadata.read_bytes()==new_meta_bytes:atomic(metadata,metaraw,new_meta_bytes)
            if installed and config.read_bytes()==original and metadata.read_bytes()==metaraw and digest_folder(dest)==stagehash:os.rename(dest,work/"rolled_back_advanced")
            adv_note("ROLLBACK",reason=type(exc).__name__,config_restored=config.read_bytes()==original,metadata_restored=metadata.read_bytes()==metaraw)
        except Exception as e:adv_note("HOLD",reason="rollback_requires_review",detail=type(e).__name__)
        return
    adv_note("PRODUCTION_ENABLED",name=name,version="1.2.1+msw.1",registered=count,providers=2,readback="OK",backend_preserved=True,other_settings_preserved=True)

if __name__=="__main__":
    try:activate_advanced_delegation()
    except Exception as exc:adv_note("STOP",reason=type(exc).__name__)
    if os.getenv("RENDER_SERVICE_ID")==SERVICE:
        print("MSWBWRAP_PREREQUISITES",json.dumps({"bwrap_present":bool(shutil.which("bwrap")),"prlimit_present":bool(shutil.which("prlimit"))}),flush=True)


# Tokenjuice: explicit manual-only local compaction, not the upstream terminal hook.
TJ_STATE=BASE/"msw-atlas-tokenjuice-20261214-r1"
TJ_REV="825eaa98214c73174156eea582042e1f8b6fdc9a"
TJ_PINS={"plugin.yaml":"2c48d090d824cd8b5d49ec321449d4a9561ce30a","__init__.py":"0cdacfdec52f615eb23269164512218f34141b92","hermes.py":"aa29a9e6f775f9c27ee5dc69f4d8c4a5a857b109","bridge.py":"da92c103d2453de2a89a21253a1ef663709e9a5a"}
TJ_LICENSE="MIT License\n\nCopyright (c) 2026 Vincent Koc\n\nPermission is hereby granted, free of charge, to any person obtaining a copy\nof this software and associated documentation files (the \"Software\"), to deal\nin the Software without restriction, including without limitation the rights\nto use, copy, modify, merge, publish, distribute, sublicense, and/or sell\ncopies of the Software, and to permit persons to whom the Software is\nfurnished to do so, subject to the following conditions:\n\nThe above copyright notice and this permission notice shall be included in all\ncopies or substantial portions of the Software.\n\nTHE SOFTWARE IS PROVIDED \"AS IS\", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR\nIMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,\nFITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE\nAUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER\nLIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,\nOUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE\nSOFTWARE.\n"
TJ_LICENSE_PIN="a7cb85a0d651801a2d601d0b31cbbc8b417dff76"
TJ_CODE=r'''"""MSW manual local compaction variant of Tokenjuice (MIT, Vincent Koc, 2026).
No terminal hook, process execution, file storage, or network access.
"""
import json
import re

NAME = 'msw_tokenjuice_compact'
LIMIT = 24000
RISK = re.compile(r'\b(?:error|warn(?:ing)?|fail(?:ed|ure)?|fatal|traceback|exception|denied|permission|timeout|panic|alert|critical|błąd|ostrzeżenie)\b', re.I)
SCHEMA = {'name': NAME, 'description': 'Manually compact exact repeated lines of successful, sanitized terminal output. Original output is retained on errors. No terminal execution or automatic transformation.', 'parameters': {'type': 'object', 'properties': {'output': {'type': 'string', 'maxLength': LIMIT}, 'returncode': {'type': 'integer'}}, 'required': ['output', 'returncode'], 'additionalProperties': False}}


def compact(args, **_):
    if type(args) is not dict or set(args) != {'output', 'returncode'} or type(args['output']) is not str or type(args['returncode']) is not int:
        return json.dumps({'ok': False, 'error': 'invalid_arguments'})
    raw = args['output']
    if len(raw) > LIMIT:
        return json.dumps({'ok': False, 'error': 'input_too_large'})
    if args['returncode'] != 0:
        return json.dumps({'ok': True, 'action': 'keep', 'reason': 'nonzero_exit'})
    if RISK.search(raw):
        return json.dumps({'ok': True, 'action': 'keep', 'reason': 'diagnostic_text'})
    lines = raw.splitlines(keepends=True)
    runs = []
    pos = 0
    while pos < len(lines):
        end = pos + 1
        while end < len(lines) and lines[end] == lines[pos]:
            end += 1
        count = end - pos
        runs.append({'line': lines[pos], 'repeat': count} if count > 1 else lines[pos])
        pos = end
    encoded = json.dumps({'ok': True, 'action': 'compact', 'encoding': 'line_runs_v1', 'runs': runs, 'line_count': len(lines), 'reversible': True}, ensure_ascii=True, separators=(',', ':'))
    if len(encoded) >= len(json.dumps(raw, ensure_ascii=True)):
        return json.dumps({'ok': True, 'action': 'keep', 'reason': 'no_savings'})
    return encoded


def register(ctx):
    ctx.register_tool(name=NAME, toolset='msw_tokenjuice', schema=SCHEMA, handler=compact)
'''
TJ_CODE_SHA="9aaf7830d1a134bf19d71f4fa1119422ba67785d9692d34282c9ce5284e9fb82"
TJ_FIXTURE=r'''import json, os, re, sys
from pathlib import Path
src = Path(sys.argv[1]); data = src.read_bytes()

def deny(event, args):
    if event.startswith(('socket.', 'subprocess.', 'sqlite3.')) or event in ('os.system', 'os.fork', 'os.posix_spawn', 'os.exec', 'os.rename', 'os.remove', 'os.mkdir'):
        raise PermissionError('offline_fixture')
    if event == 'open' and len(args) > 2 and isinstance(args[2], int) and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
        raise PermissionError('write_fixture')
sys.addaudithook(deny)
ns = {'__name__': 'msw_tokenjuice_fixture'}; exec(compile(data, 'msw_tokenjuice', 'exec'), ns)
class C:
    def register_tool(self, **kw): self.tool = kw
c = C(); ns['register'](c)
assert c.tool['name'] == 'msw_tokenjuice_compact'
f = c.tool['handler']
def call(s, rc=0): return json.loads(f({'output': s, 'returncode': rc}))
raw = 'status ok\r\n' * 100 + 'other text\n' + 'last'
r = call(raw); assert r['action'] == 'compact' and r['line_count'] == 102
restored = ''.join(v if isinstance(v, str) else v['line'] * v['repeat'] for v in r['runs']); assert restored == raw
assert call('status ok\n' * 100, 1) == {'ok': True, 'action': 'keep', 'reason': 'nonzero_exit'}
assert call('status ok\n' * 100 + 'WARNING: check logs')['reason'] == 'diagnostic_text'
assert call('unique')['reason'] == 'no_savings'
assert not call('x' * 24001)['ok']
assert not call('x', True)['ok']
assert not json.loads(f({'output': 'x', 'returncode': 0, 'command': 'not permitted'}))['ok']
print('MSWTOKENJUICE_FIXTURE_OK 9/9')
'''
TJ_FIXTURE_SHA="40bfdf4f3e975e5b7812c2397536b29131742008dede926455d29c7270a9aa74"

def tj_note(event,**details):
    print("MSWTOKENJUICE",event,json.dumps(details,sort_keys=True,separators=(",",":"))[:900],flush=True)

def activate_tokenjuice():
    if os.getenv("RENDER_SERVICE_ID")!=SERVICE:return
    os.umask(0o077)
    if not pdir(HOME) or not pdir(BASE) or not VENV.is_file():return tj_note("HOLD",reason="paths")
    TJ_STATE.mkdir(mode=0o700,exist_ok=True)
    if not pdir(TJ_STATE) or TJ_STATE.stat().st_uid!=os.geteuid() or TJ_STATE.stat().st_mode&0o077:return tj_note("HOLD",reason="state_path")
    with os.fdopen(os.open(TJ_STATE/"lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600),"w") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if (TJ_STATE/"receipt.json").exists():return tj_note("DONE",reason="existing_receipt")
        _activate_tokenjuice_locked()

def _activate_tokenjuice_locked():
    import copy
    from hermes_yaml import safe_load,roundtrip_yaml
    from tools.plugin_guard import scan_plugin,PLUGIN_SCANNER_VERSION
    from pm.plugins_state import read_home_selection
    name="tokenjuice";tool="msw_tokenjuice_compact"
    plugins=HOME/"plugins";config=HOME/"config.yaml";metadata=plugins/".install-metadata.json";dest=plugins/name
    if not pdir(plugins) or config.resolve()!=config or metadata.resolve()!=metadata:return tj_note("HOLD",reason="profile_paths")
    original=safe_bytes(config);metaraw=safe_bytes(metadata)
    initial=safe_load(original);plugs=initial["plugins"];meta=json.loads(metaraw.decode("utf-8-sig"))
    if re.search(rb"(?im)^\s*scan_on_install:\s*(false|no|off|0)\b",original):return tj_note("HOLD",reason="scanner_disabled")
    enabled=list(plugs.get("enabled") or []);entries=plugs.get("entries") or {}
    if name in enabled or name in entries or name in meta or name in (plugs.get("disabled") or []) or name in (plugs.get("disabled_by_update") or []) or os.path.lexists(dest):return tj_note("HOLD",reason="existing_or_owner_setting")
    for other in plugins.iterdir():
        if not pdir(other):continue
        for mp in (other/"plugin.yaml",other/"plugin.json"):
            if not mp.is_file():continue
            manifest=safe_load(safe_bytes(mp))
            if isinstance(manifest,dict) and (manifest.get("name")==name or tool in (manifest.get("provides_tools") or [])):return tj_note("HOLD",reason="manifest_collision")
    src=ATLAS/"profiles"/"atlas"/"plugins"/name
    if not pdir(src):return tj_note("HOLD",reason="source_missing")
    receipts=[json.loads(line) for line in safe_bytes(ATLAS/"receipts.jsonl").decode().splitlines() if line.strip()]
    if not any(x.get("plugin")==name and x.get("status")=="VERIFIED" and x.get("revision")==TJ_REV for x in receipts):return tj_note("HOLD",reason="receipt_mismatch")
    rec=json.loads(safe_bytes(src.parent/".install-metadata.json").decode("utf-8-sig")).get(name,{})
    if rec.get("revision")!=TJ_REV or rec.get("pinned") is not True or rec.get("allow_removed"):return tj_note("HOLD",reason="source_pin_mismatch")
    inputs={}
    for filename,pin in TJ_PINS.items():
        p=src/filename
        if p.resolve()!=p:return tj_note("HOLD",reason="source_path",file=filename)
        data=safe_bytes(p)
        if inbox_blob(data)!=pin:return tj_note("HOLD",reason="blob_mismatch",file=filename)
        inputs[filename]=data
    upstream_verdict=scan_plugin(src).verdict
    if upstream_verdict!="safe":return tj_note("HOLD",reason="upstream_scanner_"+upstream_verdict)
    if inbox_blob(TJ_LICENSE.encode())!=TJ_LICENSE_PIN:return tj_note("HOLD",reason="license_pin")
    if (src/"LICENSE").exists() and inbox_blob(safe_bytes(src/"LICENSE"))!=TJ_LICENSE_PIN:return tj_note("HOLD",reason="staged_license_mismatch")
    if hashlib.sha256(TJ_CODE.encode()).hexdigest()!=TJ_CODE_SHA or hashlib.sha256(TJ_FIXTURE.encode()).hexdigest()!=TJ_FIXTURE_SHA:return tj_note("HOLD",reason="local_or_fixture_pin")
    upstream=safe_load(inputs["plugin.yaml"])
    if upstream.get("name")!=name or str(upstream.get("version"))!="0.10.0" or upstream.get("requires_hermes")!=">=0.22.5":return tj_note("HOLD",reason="manifest")
    manifest={"name":name,"label":"MSW Tokenjuice – manual lossless line compaction","version":"0.10.0+msw.1","description":"Manual compaction of sanitized successful terminal output only; no binary, automatic hook or external calls.","author":upstream.get("author"),"license":"MIT","kind":"standalone","manifest_version":1,"requires_hermes":upstream.get("requires_hermes"),"provides_tools":[tool],"provides_hooks":[],"capabilities":[]}
    work=Path(tempfile.mkdtemp(prefix="batch-",dir=TJ_STATE));stage=work/name;stage.mkdir(mode=0o700)
    (stage/"plugin.yaml").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n")
    (stage/"__init__.py").write_text(TJ_CODE)
    (stage/"LICENSE").write_text(TJ_LICENSE)
    (stage/"MSW_MODIFICATIONS.md").write_text("Independent limited MIT-compatible implementation of the upstream plugin's local compaction purpose. Original automatic hook and external binary omitted; no upstream code executed. Repeated lines encoded reversibly. Vincent Koc attribution retained. Upstream pinned revision: "+TJ_REV+"\n")
    compile(TJ_CODE,"msw_tokenjuice","exec")
    verdict=scan_plugin(stage)
    if verdict.verdict!="safe":return tj_note("HOLD",reason="local_scanner_"+verdict.verdict)
    stagehash=digest_folder(stage);localrec=dict(rec)
    localrec.update(msw_local_variant="tokenjuice-manual-lossless-v1",msw_upstream_revision=TJ_REV,msw_tree_sha256=stagehash)
    loaded,why,count=test(name,stage,localrec)
    if not loaded or count!=1:return tj_note("HOLD",reason="isolated_registration",registered=count,detail=str(why)[:120])
    env=dict(PATH=str(VENV.parent)+":/usr/local/bin:/usr/bin:/bin",HOME=str(work),HERMES_HOME=str(work),PYTHONDONTWRITEBYTECODE="1",HERMES_ENABLE_PROJECT_PLUGINS="0",NO_COLOR="1",LANG="C.UTF-8")
    probe=subprocess.run([str(VENV),"-I","-B","-u","-c",TJ_FIXTURE,str(stage/"__init__.py")],cwd=work,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=27)
    if probe.returncode!=0 or b"MSWTOKENJUICE_FIXTURE_OK 9/9" not in probe.stdout:return tj_note("HOLD",reason="offline_fixture",returncode=probe.returncode)
    if digest_folder(stage)!=stagehash or config.read_bytes()!=original or metadata.read_bytes()!=metaraw or os.path.lexists(dest):return tj_note("HOLD",reason="concurrent_change")
    target=roundtrip_yaml().load(original.decode("utf-8-sig"));expected=copy.deepcopy(initial)
    for obj in (target,expected):
        obj["plugins"]["enabled"]=enabled+[name]
        if obj["plugins"].get("entries") is None:obj["plugins"]["entries"]={}
        obj["plugins"]["entries"][name]={"granted_capabilities":[],"allow_tool_override":False}
    buf=io.StringIO();roundtrip_yaml().dump(target,buf);new=buf.getvalue().encode()
    if safe_load(new)!=expected:return tj_note("HOLD",reason="config_roundtrip")
    new_meta=dict(meta);new_meta[name]=localrec;new_meta_bytes=json.dumps(new_meta,ensure_ascii=False,sort_keys=True).encode()
    (work/"config.before").write_bytes(original);(work/"metadata.before").write_bytes(metaraw)
    tj_note("TEST_PASS",source_files=len(inputs),registered=count,fixture="lossless_manual_9_of_9",scanner=PLUGIN_SCANNER_VERSION)
    installed=False
    try:
        if config.read_bytes()!=original or metadata.read_bytes()!=metaraw or os.path.lexists(dest):raise ValueError("concurrent_change")
        os.rename(stage,dest);installed=True
        atomic(metadata,new_meta_bytes,metaraw);atomic(config,new,original)
        selection=read_home_selection(HOME).get("plugins",{})
        if name not in (selection.get("enabled") or []) or safe_load(config.read_bytes())!=expected or json.loads(metadata.read_text())!=new_meta or digest_folder(dest)!=stagehash:raise ValueError("readback")
        receipt={"name":name,"version":"0.10.0+msw.1","state":"configured_enabled","upstream_revision":TJ_REV,"tree_sha256":stagehash,"registered":count,"fixture":"lossless_manual_9_of_9","readback":"OK"}
        with (TJ_STATE/"receipt.json").open("x") as f:json.dump(receipt,f,sort_keys=True)
    except Exception as exc:
        try:
            if config.read_bytes()==new:atomic(config,original,new)
            if config.read_bytes()==original and metadata.read_bytes()==new_meta_bytes:atomic(metadata,metaraw,new_meta_bytes)
            if installed and config.read_bytes()==original and metadata.read_bytes()==metaraw and digest_folder(dest)==stagehash:os.rename(dest,work/"rolled_back_tokenjuice")
            tj_note("ROLLBACK",reason=type(exc).__name__,config_restored=config.read_bytes()==original,metadata_restored=metadata.read_bytes()==metaraw)
        except Exception as e:tj_note("HOLD",reason="rollback_requires_review",detail=type(e).__name__)
        return
    tj_note("PRODUCTION_ENABLED",name=name,version="0.10.0+msw.1",registered=count,readback="OK",mode="manual_lossless_only",other_settings_preserved=True)

if __name__=="__main__":
    try:activate_tokenjuice()
    except Exception as exc:tj_note("STOP",reason=type(exc).__name__)


# Local observation batch: privacy-minimized TraceGraph and telemetry events.
OBS_STATE=BASE/"msw-atlas-observability-20261214-r1"
TRACE_LICENSE="MIT License\n\nCopyright (c) 2026 lothaire\n\nPermission is hereby granted, free of charge, to any person obtaining a copy\nof this software and associated documentation files (the \"Software\"), to deal\nin the Software without restriction, including without limitation the rights\nto use, copy, modify, merge, publish, distribute, sublicense, and/or sell\ncopies of the Software, and to permit persons to whom the Software is\nfurnished to do so, subject to the following conditions:\n\nThe above copyright notice and this permission notice shall be included in all\ncopies or substantial portions of the Software.\n\nTHE SOFTWARE IS PROVIDED \"AS IS\", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR\nIMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,\nFITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE\nAUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER\nLIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,\nOUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE\nSOFTWARE.\n"
TELEM_LICENSE="MIT License\n\nCopyright (c) 2026 nujovich\n\nPermission is hereby granted, free of charge, to any person obtaining a copy\nof this software and associated documentation files (the \"Software\"), to deal\nin the Software without restriction, including without limitation the rights\nto use, copy, modify, merge, publish, distribute, sublicense, and/or sell\ncopies of the Software, and to permit persons to whom the Software is\nfurnished to do so, subject to the following conditions:\n\nThe above copyright notice and this permission notice shall be included in all\ncopies or substantial portions of the Software.\n\nTHE SOFTWARE IS PROVIDED \"AS IS\", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR\nIMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,\nFITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE\nAUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER\nLIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,\nOUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE\nSOFTWARE.\n"
TRACE_ENTRY=r'''"""MSW reduced, offline Hermes Trace using the original MIT TraceGraph.
Bounded in-memory event graph; no text, model names, raw IDs or exported files.
"""
import json
import hashlib
import os
import threading
from collections import OrderedDict
from .tracer import TraceGraph

_lock=threading.RLock()
_key=os.urandom(16)
_graphs=OrderedDict()
_done=dict(turns=0,llm_calls=0,tool_calls=0,errors=0)
_max_sessions=32
_max_turns=16
_max_spans=128

def _anon(v):
    if not isinstance(v,str) or not v or len(v)>512:return ""
    return hashlib.blake2b(v.encode("utf-8","replace"),key=_key,digest_size=12).hexdigest()

def _graph(session_id):
    ident=_anon(session_id)
    if not ident:return None
    if ident not in _graphs:
        if len(_graphs)>=_max_sessions:_graphs.popitem(last=False)
        _graphs[ident]=TraceGraph(session_id=ident)
    _graphs.move_to_end(ident)
    return _graphs[ident]

def _stats(g):
    spans=[s for t in g.turns for s in t.spans]
    return dict(turns=len(g.turns),llm_calls=sum(s.kind=="llm_call" for s in spans),
        tool_calls=sum(s.kind=="tool_call" for s in spans),errors=sum(s.status=="error" for s in spans))

def _event(kind,session_id="",**kw):
    try:
        with _lock:
            ident=_anon(session_id)
            if not ident:return
            if kind=="end":
                g=_graphs.pop(ident,None)
                if g:
                    g.finalize(completed=kw.get("completed") is True,interrupted=kw.get("interrupted") is True)
                    for k,v in _stats(g).items():_done[k]+=v
                return
            g=_graph(session_id)
            if g is None:return
            g.ensure_started()
            if kind=="turn":
                if len(g.turns)>=_max_turns:
                    old=g.turns.pop(0)
                    _done["turns"]+=1
                    _done["llm_calls"]+=sum(s.kind=="llm_call" for s in old.spans)
                    _done["tool_calls"]+=sum(s.kind=="tool_call" for s in old.spans)
                    _done["errors"]+=sum(s.status=="error" for s in old.spans)
                g._active_tool_spans.clear()
                g._active_llm_span=None
                g.start_turn()
            elif kind=="reply":g.end_turn()
            elif kind in ("api_begin","tool_begin"):
                if g._current_turn is None:g.start_turn()
                if len(g._current_turn.spans)>=_max_spans:return
                if kind=="api_begin":g.start_llm_call()
                else:g.start_tool_call("tool",_anon(kw.get("tool_call_id")))
            elif kind=="api_end":g.end_llm_call(status="completed")
            elif kind=="api_error":g.end_llm_call(status="error")
            elif kind=="tool_end":
                status=kw.get("status")
                state="error" if status in ("error","failed","failure") else "completed" if status in ("ok","completed","success") else "unknown"
                g.end_tool_call("tool",_anon(kw.get("tool_call_id")),status=state)
    except Exception:
        return None

def _callback(kind):
    def handle(session_id="",**kw):
        _event(kind,session_id,**kw)
    return handle

def _summary(raw_args=""):
    with _lock:
        d=dict(_done)
        for g in _graphs.values():
            for k,v in _stats(g).items():d[k]+=v
        return json.dumps(dict(d,scope="process_only",active_graphs=len(_graphs),content_stored=False,
            raw_session_ids_stored=False,export=False,retention_bounded=True),sort_keys=True)

def register(ctx):
    for hook,kind in (("pre_llm_call","turn"),("post_llm_call","reply"),("pre_api_request","api_begin"),
        ("post_api_request","api_end"),("api_request_error","api_error"),("pre_tool_call","tool_begin"),
        ("post_tool_call","tool_end"),("on_session_finalize","end"),("on_session_reset","end")):
        ctx.register_hook(hook,_callback(kind))
    ctx.register_command("msw-trace",_summary,description="Aggregate redacted local execution graphs.",args_hint="")
'''
TELEM_ENTRY=r'''"""MSW reduced, local-only adaptation of MIT Hermes Telemetry (nujovich).
Observe actual reported usage, latency and error events without budgets or payloads.
"""
import json
import math
from collections import deque
from threading import RLock
_lock=RLock()
_counts=dict(api_completed=0,api_errors=0,tool_events=0,tool_errors=0,tool_unknown=0,
    input_tokens=0,output_tokens=0,usage_missing=0)
_api_ms=deque(maxlen=1024)
_tool_ms=deque(maxlen=1024)

def _n(v):
    return v if type(v) is int and 0<=v<=1000000000 else 0
def _latency(v,scale):
    if type(v) not in (int,float) or not 0<=v<=86400000 or not math.isfinite(v):return None
    return round(v*scale)
def _api(usage=None,api_duration=None,**_):
    with _lock:
        _counts["api_completed"]+=1
        if isinstance(usage,dict) and any(type(usage.get(k)) is int and usage[k]>=0 for k in ("input_tokens","output_tokens")):
            _counts["input_tokens"]+=_n(usage.get("input_tokens"))
            _counts["output_tokens"]+=_n(usage.get("output_tokens"))
        else:_counts["usage_missing"]+=1
        ms=_latency(api_duration,1000)
        if ms is not None:_api_ms.append(ms)
def _error(**_):
    with _lock:_counts["api_errors"]+=1
def _tool(status="",duration_ms=None,**_):
    with _lock:
        _counts["tool_events"]+=1
        if status in ("error","failed","failure"):_counts["tool_errors"]+=1
        elif status not in ("ok","completed","success"):_counts["tool_unknown"]+=1
        ms=_latency(duration_ms,1)
        if ms is not None:_tool_ms.append(ms)
def _quantiles(q):
    s=sorted(q)
    return dict(samples=len(s),p50_ms=s[math.ceil(.5*len(s))-1] if s else None,
        p95_ms=s[math.ceil(.95*len(s))-1] if s else None)
def _summary(raw_args=""):
    with _lock:
        return json.dumps(dict(_counts,api_latency=_quantiles(_api_ms),tool_latency=_quantiles(_tool_ms),
            scope="process_only",reported_usage_only=True,billing="not_measured",budget_enforcement=False),sort_keys=True)
def register(ctx):
    ctx.register_hook("post_api_request",_api)
    ctx.register_hook("api_request_error",_error)
    ctx.register_hook("post_tool_call",_tool)
    ctx.register_command("msw-telemetry",_summary,description="Local aggregate usage, latency and errors.",args_hint="")
'''
OBS_SPECS=[
    dict(name="hermes-trace",revision="787d0d920793ca8c84956199aefc0d6ee80400ed",version="0.1.0+msw.1",
        pins={"plugin.yaml":"a7967c64bd611b4d3e43be014fd5949fe139fded","__init__.py":"dacef57ba4761aa37a44af41b4cc51d7fe02499f","tracer.py":"8c3be83c50dd2031155058f54b29b191a343628f"},
        license=TRACE_LICENSE,license_pin="e506697a63723923ed9a972807cb420e29329bc3",code=TRACE_ENTRY,keep=["tracer.py"],
        command="msw-trace",hooks=["pre_llm_call","post_llm_call","pre_api_request","post_api_request","api_request_error","pre_tool_call","post_tool_call","on_session_finalize","on_session_reset"],mode="redacted_memory_graph"),
    dict(name="hermes-telemetry",revision="ce308e32a4a35257b686c613bfff998ca43edee5",version="0.10.0+msw.1",
        pins={"plugin.yaml":"9d55acf402d03f2d0783683a8499ff3522586ff8","__init__.py":"c36c9abb3e565708790e04e32e7f8e873fbca051"},
        license=TELEM_LICENSE,license_pin="50bb5d65df988d759ac795fc8daec36e7781358f",code=TELEM_ENTRY,keep=[],
        command="msw-telemetry",hooks=["post_api_request","api_request_error","post_tool_call"],mode="local_observe_only"),
]
OBS_FIXTURE=r'''import importlib.util,json,os,sys
from pathlib import Path
src=Path(sys.argv[1]);name=sys.argv[2]
def deny(event,args):
    if event.startswith(("socket.","subprocess.","sqlite3.")) or event in ("os.system","os.fork","os.posix_spawn","os.exec","os.rename","os.remove","os.mkdir"):
        raise PermissionError("offline_fixture")
    if event=="open" and len(args)>2 and isinstance(args[2],int) and args[2]&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND):
        raise PermissionError("no_write")
sys.addaudithook(deny)
spec=importlib.util.spec_from_file_location("obs_fixture",src/"__init__.py",submodule_search_locations=[str(src)])
m=importlib.util.module_from_spec(spec);sys.modules[spec.name]=m;spec.loader.exec_module(m)
class C:
    def __init__(self):self.h={};self.c={}
    def register_hook(self,n,f):self.h[n]=f
    def register_command(self,n,f,**kw):self.c[n]=f
c=C();m.register(c)
if name=="hermes-trace":
    assert len(c.h)==9 and set(c.c)=={"msw-trace"}
    v=dict(session_id="PRIVATE_FIXTURE",user_message="PRIVATE_FIXTURE",args={"secret":"PRIVATE_FIXTURE"})
    c.h["pre_llm_call"](**v);c.h["pre_api_request"](**v);c.h["api_request_error"](**v)
    c.h["pre_tool_call"](**v,tool_call_id="PRIVATE_CALL")
    c.h["post_tool_call"](**v,tool_call_id="PRIVATE_CALL",status="success")
    c.h["post_llm_call"](**v,assistant_response="PRIVATE_FIXTURE")
    out=c.c["msw-trace"]();d=json.loads(out)
    assert [d[k] for k in ("turns","llm_calls","tool_calls","errors","active_graphs")]==[1,1,1,1,1]
    assert "PRIVATE_" not in out
    assert "PRIVATE_" not in str([g.to_dict() for g in m._graphs.values()])
    c.h["on_session_finalize"](**v,completed=True)
    d=json.loads(c.c["msw-trace"]())
    assert d["active_graphs"]==0 and d["llm_calls"]==1 and d["errors"]==1
else:
    assert len(c.h)==3 and set(c.c)=={"msw-telemetry"}
    c.h["post_api_request"](usage={"input_tokens":20,"output_tokens":5},api_duration=.2,session_id="PRIVATE_FIXTURE")
    c.h["post_api_request"](usage=None,api_duration=.8)
    c.h["api_request_error"](error={"message":"PRIVATE_FIXTURE"})
    c.h["post_tool_call"](status="error",duration_ms=80,result="PRIVATE_FIXTURE")
    c.h["post_tool_call"](status="unknown",duration_ms=20)
    out=c.c["msw-telemetry"]();d=json.loads(out)
    assert [d[k] for k in ("api_completed","api_errors","tool_events","tool_errors","tool_unknown","input_tokens","output_tokens","usage_missing")]==[2,1,2,1,1,20,5,1]
    assert d["api_latency"]=={"samples":2,"p50_ms":200,"p95_ms":800}
    assert d["tool_latency"]["p95_ms"]==80 and "PRIVATE_" not in out
    assert d["billing"]=="not_measured" and d["budget_enforcement"] is False
print("MSWOBS_FIXTURE_OK")
'''
def obs_note(event,**details):
    print("MSWOBS",event,json.dumps(details,sort_keys=True,separators=(",",":"))[:900],flush=True)

def _admit_observer(spec):
    import copy
    from hermes_yaml import safe_load,roundtrip_yaml
    from tools.plugin_guard import scan_plugin,PLUGIN_SCANNER_VERSION
    from pm.plugins_state import read_home_selection
    name=spec["name"];plugins=HOME/"plugins";config=HOME/"config.yaml";metadata=plugins/".install-metadata.json";dest=plugins/name
    receipt_path=OBS_STATE/(name+".json")
    if receipt_path.exists():return obs_note("DONE",name=name,reason="existing_receipt")
    original=safe_bytes(config);metaraw=safe_bytes(metadata)
    initial=safe_load(original);plugs=initial["plugins"];meta=json.loads(metaraw.decode("utf-8-sig"))
    def hold(reason,**kw):return obs_note("HOLD",name=name,reason=reason,**kw)
    if re.search(rb"(?im)^\s*scan_on_install:\s*(false|no|off|0)\b",original):return hold("scanner_disabled")
    enabled=list(plugs.get("enabled") or []);entries=plugs.get("entries") or {}
    if name in enabled or name in entries or name in meta or name in (plugs.get("disabled") or []) or name in (plugs.get("disabled_by_update") or []) or os.path.lexists(dest):return hold("existing_or_owner_setting")
    for other in plugins.iterdir():
        if not pdir(other):continue
        for mp in (other/"plugin.yaml",other/"plugin.json"):
            if not mp.is_file():continue
            manifest=safe_load(safe_bytes(mp))
            if isinstance(manifest,dict) and (manifest.get("name")==name or any(spec["command"] in (manifest.get(k) or []) for k in ("commands","provides_commands"))):return hold("manifest_collision")
    src=ATLAS/"profiles"/"atlas"/"plugins"/name
    if not pdir(src):return hold("source_missing")
    records=[json.loads(line) for line in safe_bytes(ATLAS/"receipts.jsonl").decode().splitlines() if line.strip()]
    if not any(x.get("plugin")==name and x.get("status")=="VERIFIED" and x.get("revision")==spec["revision"] for x in records):return hold("receipt_mismatch")
    rec=json.loads(safe_bytes(src.parent/".install-metadata.json").decode("utf-8-sig")).get(name,{})
    if rec.get("revision")!=spec["revision"] or rec.get("pinned") is not True or rec.get("allow_removed"):return hold("source_pin_mismatch")
    inputs={}
    for filename,pin in spec["pins"].items():
        p=src/filename
        if p.resolve()!=p:return hold("source_path",file=filename)
        data=safe_bytes(p)
        if inbox_blob(data)!=pin:return hold("blob_mismatch",file=filename)
        inputs[filename]=data
    license_bytes=spec["license"].encode()
    if inbox_blob(license_bytes)!=spec["license_pin"]:return hold("license_pin")
    upstream=scan_plugin(src)
    if upstream.verdict!="safe":return hold("upstream_scanner_"+upstream.verdict)
    manifest=safe_load(inputs["plugin.yaml"])
    if manifest.get("name")!=name or str(manifest.get("version"))!=spec["version"].split("+")[0]:return hold("manifest")
    # Keep only verified runtime code required by the reduced implementation.
    new_manifest=dict(name=name,version=spec["version"],kind="standalone",license="MIT",
        description="MSW "+spec["mode"]+"; no external calls or captured conversation content.",
        provides_tools=[],provides_hooks=spec["hooks"],commands=[spec["command"]])
    work=Path(tempfile.mkdtemp(prefix=name+"-",dir=OBS_STATE));stage=work/name;stage.mkdir(mode=0o700)
    (stage/"plugin.yaml").write_text(json.dumps(new_manifest,indent=2)+"\n")
    (stage/"__init__.py").write_text(spec["code"])
    (stage/"LICENSE").write_bytes(license_bytes)
    for f in spec["keep"]:(stage/f).write_bytes(inputs[f])
    for f in stage.glob("*.py"):compile(f.read_bytes(),f.name,"exec")
    local=scan_plugin(stage)
    if local.verdict!="safe":return hold("local_scanner_"+local.verdict)
    stagehash=digest_folder(stage);localrec=dict(rec)
    localrec.update(msw_local_variant=spec["mode"],msw_upstream_revision=spec["revision"],msw_tree_sha256=stagehash)
    loaded,why,count=test(name,stage,localrec)
    if not loaded or count<len(spec["hooks"])+1:return hold("isolated_registration",registered=count,detail=str(why)[:120])
    env=dict(PATH=str(VENV.parent)+":/usr/local/bin:/usr/bin:/bin",HOME=str(work),HERMES_HOME=str(work),PYTHONDONTWRITEBYTECODE="1",PYTHONNOUSERSITE="1",HERMES_ENABLE_PROJECT_PLUGINS="0",NO_COLOR="1",LANG="C.UTF-8")
    probe=subprocess.run([str(VENV),"-I","-B","-u","-c",OBS_FIXTURE,str(stage),name],cwd=work,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=27)
    if probe.returncode!=0 or b"MSWOBS_FIXTURE_OK" not in probe.stdout:return hold("offline_fixture",returncode=probe.returncode)
    if digest_folder(stage)!=stagehash or config.read_bytes()!=original or metadata.read_bytes()!=metaraw or os.path.lexists(dest):return hold("concurrent_change")
    target=roundtrip_yaml().load(original.decode("utf-8-sig"));expected=copy.deepcopy(initial)
    for obj in (target,expected):
        obj["plugins"]["enabled"]=enabled+[name]
        if obj["plugins"].get("entries") is None:obj["plugins"]["entries"]={}
        obj["plugins"]["entries"][name]={"granted_capabilities":[],"allow_tool_override":False}
    buf=io.StringIO();roundtrip_yaml().dump(target,buf);new=buf.getvalue().encode()
    if safe_load(new)!=expected:return hold("config_roundtrip")
    new_meta=dict(meta);new_meta[name]=localrec;new_meta_bytes=json.dumps(new_meta,ensure_ascii=False,sort_keys=True).encode()
    (work/"config.before").write_bytes(original);(work/"metadata.before").write_bytes(metaraw)
    obs_note("TEST_PASS",name=name,source_files=len(inputs),registered=count,fixture=spec["mode"],scanner=PLUGIN_SCANNER_VERSION)
    installed=False
    try:
        if config.read_bytes()!=original or metadata.read_bytes()!=metaraw or os.path.lexists(dest):raise ValueError("concurrent_change")
        os.rename(stage,dest);installed=True
        atomic(metadata,new_meta_bytes,metaraw);atomic(config,new,original)
        selection=read_home_selection(HOME).get("plugins",{})
        if name not in (selection.get("enabled") or []) or safe_load(config.read_bytes())!=expected or json.loads(metadata.read_text())!=new_meta or digest_folder(dest)!=stagehash:raise ValueError("readback")
        receipt=dict(name=name,version=spec["version"],state="configured_enabled",upstream_revision=spec["revision"],tree_sha256=stagehash,registered=count,mode=spec["mode"],readback="OK")
        with receipt_path.open("x") as f:json.dump(receipt,f,sort_keys=True)
    except Exception as exc:
        try:
            if config.read_bytes()==new:atomic(config,original,new)
            if config.read_bytes()==original and metadata.read_bytes()==new_meta_bytes:atomic(metadata,metaraw,new_meta_bytes)
            if installed and config.read_bytes()==original and metadata.read_bytes()==metaraw and digest_folder(dest)==stagehash:os.rename(dest,work/("rolled_back_"+name))
            obs_note("ROLLBACK",name=name,reason=type(exc).__name__,config_restored=config.read_bytes()==original,metadata_restored=metadata.read_bytes()==metaraw)
        except Exception as e:hold("rollback_requires_review",detail=type(e).__name__)
        return
    obs_note("PRODUCTION_ENABLED",name=name,version=spec["version"],registered=count,readback="OK",mode=spec["mode"],other_settings_preserved=True)

def activate_observability_batch():
    if os.getenv("RENDER_SERVICE_ID")!=SERVICE:return
    os.umask(0o077)
    if not pdir(HOME) or not pdir(BASE) or not VENV.is_file():return obs_note("HOLD",reason="paths")
    OBS_STATE.mkdir(mode=0o700,exist_ok=True)
    if not pdir(OBS_STATE) or OBS_STATE.stat().st_uid!=os.geteuid() or OBS_STATE.stat().st_mode&0o077:return obs_note("HOLD",reason="state_path")
    with os.fdopen(os.open(OBS_STATE/"lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600),"w") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        for spec in OBS_SPECS:
            try:_admit_observer(spec)
            except Exception as e:obs_note("STOP",name=spec["name"],reason=type(e).__name__)

if __name__=="__main__":
    try:activate_observability_batch()
    except Exception as exc:obs_note("STOP",reason=type(exc).__name__)


# Toolaria: deliberately limited manual preview using pinned pure upstream excerpt module.
TLA_STATE=BASE/"msw-atlas-toolar-20261214-r1"
TLA_REV="f6cde55155dfd00833184f7e752bcb053e6d10d2"
TLA_PINS={"plugin.yaml":"a90b425619cd58aeaee94f2b8f96590d796a21dc","__init__.py":"51b1785407a9aa8b09565765a9708a941d2f0d26","excerpt.py":"9d8240b5d7c006fec32a52a1a2446aaa9801aca3","LICENSE":"734264a49f83ac485e1e6c2327cedc0bd585632e"}
TLA_CODE=r'''"""MSW manual preview adapter for Toolaria (MIT, Sahil Saghir, 2026).
Only the pinned pure excerpt module is used. No hooks, blob store or passref.
"""
import json
from .excerpt import detect_type, build_excerpt_meta

NAME = 'msw_toolaria_preview'
SCHEMA = {'name': NAME, 'description': 'Build a bounded preview of supplied synthetic or already sanitized text using Toolaria. The preview is never the complete result and nothing is stored or forwarded.', 'parameters': {'type': 'object', 'properties': {'text': {'type': 'string', 'maxLength': 32000}, 'max_chars': {'type': 'integer', 'minimum': 400, 'maximum': 4000}}, 'required': ['text', 'max_chars'], 'additionalProperties': False}}


def preview(args, **_):
    if type(args) is not dict or set(args) != {'text', 'max_chars'} or type(args['text']) is not str or type(args['max_chars']) is not int:
        return json.dumps({'ok': False, 'error': 'invalid_input'})
    raw, cap = args['text'], args['max_chars']
    if not 400 <= cap <= 4000 or len(raw) > 32000 or len(raw.encode('utf-8', 'surrogatepass')) > 64000:
        return json.dumps({'ok': False, 'error': 'bounds'})
    if any(ord(c) < 32 and c not in '\n\r\t' for c in raw):
        return json.dumps({'ok': False, 'error': 'control_characters'})
    try:
        kind, _ = detect_type(raw)
        text, meta = build_excerpt_meta(raw, kind, {'excerpt_max_chars': cap, 'head_lines': 12, 'tail_lines': 6, 'json_head_items': 3, 'json_tail_items': 2, 'error_line_patterns': ['error', 'warning', 'failed', 'exception', 'traceback', 'błąd']})
        if not isinstance(text, str) or len(text) > cap or kind not in ('json', 'text', 'html', 'code'):
            return json.dumps({'ok': False, 'error': 'invalid_preview'})
        return json.dumps({'ok': True, 'preview': text, 'kind': kind, 'original_chars': len(raw), 'preview_chars': len(text), 'cap': cap, 'cap_truncated': bool(meta.get('truncated')), 'preview_only': True, 'complete_result': False, 'stored': False, 'forwarded': False}, ensure_ascii=True)
    except (ValueError, TypeError, RecursionError, UnicodeError, IndexError, KeyError):
        return json.dumps({'ok': False, 'error': 'preview_failed'})


def register(ctx):
    ctx.register_tool(name=NAME, toolset='msw_toolaria', schema=SCHEMA, handler=preview)
'''
TLA_CODE_SHA="5e34367d09d2452e96aad13661f53cb73e774d4fc6531f1f88db61451154de90"
TLA_FIXTURE=r'''import json, sys, os, importlib.util, re, functools
from pathlib import Path
src = Path(sys.argv[1]).resolve()

def deny(event,args):
    if event.startswith(('socket.','subprocess.','sqlite3.')) or event in ('os.system','os.fork','os.posix_spawn','os.exec','os.rename','os.remove','os.mkdir'):
        raise PermissionError('offline_fixture')
    if event == 'open':
        if len(args)>2 and isinstance(args[2],int) and args[2]&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND):
            raise PermissionError('write_fixture')
        if isinstance(args[0],str) and args[0].startswith('/var/data/msw-hermes/home/'):
            raise PermissionError('production_home')
sys.addaudithook(deny)
spec=importlib.util.spec_from_file_location('msw_toolaria_fixture',src/'__init__.py',submodule_search_locations=[str(src)])
m=importlib.util.module_from_spec(spec);sys.modules[spec.name]=m;spec.loader.exec_module(m)
class C:
    def register_tool(self,**kwargs): self.tool=kwargs
c=C();m.register(c)
assert c.tool['name']=='msw_toolaria_preview'
f=c.tool['handler']
def call(s, cap=1000): return json.loads(f({'text':s,'max_chars':cap}))
r=call('start\n'+'routine status line\n'*80+'ERROR: synthetic issue\n'+'other\n'*60+'tail marker\n',1000)
assert r['ok'] and r['preview_only'] and not r['complete_result'] and not r['stored'] and not r['forwarded']
assert r['kind']=='text' and 'start' in r['preview'] and 'ERROR: synthetic issue' in r['preview'] and 'tail marker' in r['preview']
assert r['preview_chars']==len(r['preview']) and r['preview_chars']<=1000
s=json.dumps([{'id':i,'state':'ok'} for i in range(100)])
r=call(s,800); assert r['ok'] and r['kind']=='json' and r['preview_chars']<=800
r=call('import math\n'+'print(1)\n'*100,400); assert r['ok'] and r['kind']=='code' and r['preview_chars']<=400
r=call('<html><body>sample</body></html>',400); assert r['ok'] and r['kind']=='html'
assert not call('x',399)['ok'] and not call('x',4001)['ok']
assert not call('x',True)['ok'] and not call('x'*32001)['ok']
assert not call('😀'*16001)['ok'] and not call('x\x00y')['ok']
assert not json.loads(f({'text':'test','max_chars':400,'path':'/var/data'}))['ok']
r=call('',400); assert r['ok'] and not r['complete_result']
print('MSWTOOLARIA_FIXTURE_OK 12/12')
'''
TLA_FIXTURE_SHA="52b5393f2eae11e336e47e9342963ebb177f07d35b733cba7d73884637237c7c"

def tla_note(event,**details):
    print("MSWTOOLARIA",event,json.dumps(details,sort_keys=True,separators=(",",":"))[:900],flush=True)

def activate_toolaria():
    if os.getenv("RENDER_SERVICE_ID")!=SERVICE:return
    os.umask(0o077)
    if not pdir(HOME) or not pdir(BASE) or not VENV.is_file():return tla_note("HOLD",reason="paths")
    TLA_STATE.mkdir(mode=0o700,exist_ok=True)
    if not pdir(TLA_STATE) or TLA_STATE.stat().st_uid!=os.geteuid() or TLA_STATE.stat().st_mode&0o077:return tla_note("HOLD",reason="state_path")
    with os.fdopen(os.open(TLA_STATE/"lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600),"w") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if (TLA_STATE/"receipt.json").exists():return tla_note("DONE",reason="existing_receipt")
        _activate_toolaria_locked()

def _activate_toolaria_locked():
    import copy
    from hermes_yaml import safe_load,roundtrip_yaml
    from tools.plugin_guard import scan_plugin,PLUGIN_SCANNER_VERSION
    from pm.plugins_state import read_home_selection
    name="toolaria";tool="msw_toolaria_preview"
    plugins=HOME/"plugins";config=HOME/"config.yaml";metadata=plugins/".install-metadata.json";dest=plugins/name
    if not pdir(plugins) or config.resolve()!=config or metadata.resolve()!=metadata:return tla_note("HOLD",reason="profile_paths")
    original=safe_bytes(config);metaraw=safe_bytes(metadata)
    initial=safe_load(original);plugs=initial["plugins"];meta=json.loads(metaraw.decode("utf-8-sig"))
    if re.search(rb"(?im)^\s*scan_on_install:\s*(false|no|off|0)\b",original):return tla_note("HOLD",reason="scanner_disabled")
    enabled=list(plugs.get("enabled") or []);entries=plugs.get("entries") or {}
    if name in enabled or name in entries or name in meta or name in (plugs.get("disabled") or []) or name in (plugs.get("disabled_by_update") or []) or os.path.lexists(dest):return tla_note("HOLD",reason="existing_or_owner_setting")
    for other in plugins.iterdir():
        if not pdir(other):continue
        for mp in (other/"plugin.yaml",other/"plugin.json"):
            if not mp.is_file():continue
            manifest=safe_load(safe_bytes(mp))
            if isinstance(manifest,dict) and (manifest.get("name")==name or tool in (manifest.get("provides_tools") or [])):return tla_note("HOLD",reason="manifest_collision")
    src=ATLAS/"profiles"/"atlas"/"plugins"/name
    if not pdir(src):return tla_note("HOLD",reason="source_missing")
    receipts=[json.loads(line) for line in safe_bytes(ATLAS/"receipts.jsonl").decode().splitlines() if line.strip()]
    if not any(x.get("plugin")==name and x.get("status")=="VERIFIED" and x.get("revision")==TLA_REV for x in receipts):return tla_note("HOLD",reason="receipt_mismatch")
    rec=json.loads(safe_bytes(src.parent/".install-metadata.json").decode("utf-8-sig")).get(name,{})
    if rec.get("revision")!=TLA_REV or rec.get("pinned") is not True or rec.get("allow_removed"):return tla_note("HOLD",reason="source_pin_mismatch")
    inputs={}
    for filename,pin in TLA_PINS.items():
        p=src/filename
        if p.resolve()!=p:return tla_note("HOLD",reason="source_path",file=filename)
        data=safe_bytes(p)
        if inbox_blob(data)!=pin:return tla_note("HOLD",reason="blob_mismatch",file=filename)
        inputs[filename]=data
    upstream_verdict=scan_plugin(src).verdict
    if upstream_verdict!="safe":return tla_note("HOLD",reason="upstream_scanner_"+upstream_verdict)
    if hashlib.sha256(TLA_CODE.encode()).hexdigest()!=TLA_CODE_SHA or hashlib.sha256(TLA_FIXTURE.encode()).hexdigest()!=TLA_FIXTURE_SHA:return tla_note("HOLD",reason="local_or_fixture_pin")
    upstream=safe_load(inputs["plugin.yaml"])
    if upstream.get("name")!=name or str(upstream.get("version"))!="3.1.2" or upstream.get("requires_hermes")!=">=0.21":return tla_note("HOLD",reason="manifest")
    manifest={"name":name,"label":"MSW Toolaria – manual preview only","version":"3.1.2+msw.1","description":"Manual bounded preview of synthetic or sanitized text only; no hooks, middleware, blob store, pass-by-reference or network.","author":upstream.get("author"),"license":"MIT","kind":"standalone","manifest_version":1,"requires_hermes":upstream.get("requires_hermes"),"provides_tools":[tool],"provides_hooks":[],"capabilities":[]}
    work=Path(tempfile.mkdtemp(prefix="batch-",dir=TLA_STATE));stage=work/name;stage.mkdir(mode=0o700)
    (stage/"plugin.yaml").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n")
    (stage/"__init__.py").write_text(TLA_CODE)
    for filename in ("LICENSE","excerpt.py"):(stage/filename).write_bytes(inputs[filename])
    (stage/"MSW_MODIFICATIONS.md").write_text("Limited manual adaptation of MIT-licensed Toolaria 3.1.2. The pinned original excerpt.py is preserved; replaced root entry and manifest. Removed automatic hooks, middleware, storage, forwarding and external integrations. Copyright Sahil Saghir retained. Upstream revision: "+TLA_REV+"\n")
    for p in stage.glob("*.py"):compile(p.read_bytes(),p.name,"exec")
    verdict=scan_plugin(stage)
    if verdict.verdict!="safe":return tla_note("HOLD",reason="local_scanner_"+verdict.verdict)
    stagehash=digest_folder(stage);localrec=dict(rec)
    localrec.update(msw_local_variant="toolaria-manual-preview-v1",msw_upstream_revision=TLA_REV,msw_tree_sha256=stagehash)
    loaded,why,count=test(name,stage,localrec)
    if not loaded or count!=1:return tla_note("HOLD",reason="isolated_registration",registered=count,detail=str(why)[:120])
    env=dict(PATH=str(VENV.parent)+":/usr/local/bin:/usr/bin:/bin",HOME=str(work),HERMES_HOME=str(work),PYTHONDONTWRITEBYTECODE="1",HERMES_ENABLE_PROJECT_PLUGINS="0",NO_COLOR="1",LANG="C.UTF-8")
    probe=subprocess.run([str(VENV),"-I","-B","-u","-c",TLA_FIXTURE,str(stage)],cwd=work,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=27)
    if probe.returncode!=0 or b"MSWTOOLARIA_FIXTURE_OK 12/12" not in probe.stdout:return tla_note("HOLD",reason="offline_fixture",returncode=probe.returncode)
    if digest_folder(stage)!=stagehash or config.read_bytes()!=original or metadata.read_bytes()!=metaraw or os.path.lexists(dest):return tla_note("HOLD",reason="concurrent_change")
    target=roundtrip_yaml().load(original.decode("utf-8-sig"));expected=copy.deepcopy(initial)
    for obj in (target,expected):
        obj["plugins"]["enabled"]=enabled+[name]
        if obj["plugins"].get("entries") is None:obj["plugins"]["entries"]={}
        obj["plugins"]["entries"][name]={"granted_capabilities":[],"allow_tool_override":False}
    buf=io.StringIO();roundtrip_yaml().dump(target,buf);new=buf.getvalue().encode()
    if safe_load(new)!=expected:return tla_note("HOLD",reason="config_roundtrip")
    new_meta=dict(meta);new_meta[name]=localrec;new_meta_bytes=json.dumps(new_meta,ensure_ascii=False,sort_keys=True).encode()
    (work/"config.before").write_bytes(original);(work/"metadata.before").write_bytes(metaraw)
    tla_note("TEST_PASS",source_files=len(inputs),registered=count,fixture="manual_preview_12_of_12",scanner=PLUGIN_SCANNER_VERSION)
    installed=False
    try:
        if config.read_bytes()!=original or metadata.read_bytes()!=metaraw or os.path.lexists(dest):raise ValueError("concurrent_change")
        os.rename(stage,dest);installed=True
        atomic(metadata,new_meta_bytes,metaraw);atomic(config,new,original)
        selection=read_home_selection(HOME).get("plugins",{})
        if name not in (selection.get("enabled") or []) or safe_load(config.read_bytes())!=expected or json.loads(metadata.read_text())!=new_meta or digest_folder(dest)!=stagehash:raise ValueError("readback")
        receipt={"name":name,"version":"3.1.2+msw.1","state":"configured_enabled","upstream_revision":TLA_REV,"tree_sha256":stagehash,"registered":count,"fixture":"manual_preview_12_of_12","readback":"OK"}
        with (TLA_STATE/"receipt.json").open("x") as f:json.dump(receipt,f,sort_keys=True)
    except Exception as exc:
        try:
            if config.read_bytes()==new:atomic(config,original,new)
            if config.read_bytes()==original and metadata.read_bytes()==new_meta_bytes:atomic(metadata,metaraw,new_meta_bytes)
            if installed and config.read_bytes()==original and metadata.read_bytes()==metaraw and digest_folder(dest)==stagehash:os.rename(dest,work/"rolled_back_toolaria")
            tla_note("ROLLBACK",reason=type(exc).__name__,config_restored=config.read_bytes()==original,metadata_restored=metadata.read_bytes()==metaraw)
        except Exception as e:tla_note("HOLD",reason="rollback_requires_review",detail=type(e).__name__)
        return
    tla_note("PRODUCTION_ENABLED",name=name,version="3.1.2+msw.1",registered=count,readback="OK",mode="manual_preview_only",other_settings_preserved=True)

if __name__=="__main__":
    try:activate_toolaria()
    except Exception as exc:tla_note("STOP",reason=type(exc).__name__)


# MSWMEMLOCK controlled admission: pinned Atlas source, no paid services or downloads.
# This runs after the other idempotent activation jobs and keeps their receipts intact.
if __name__ == "__main__":
    try:
        from importlib.util import module_from_spec as _msw_module_from_spec
        from importlib.util import spec_from_file_location as _msw_spec_from_file_location
        _mem_src = Path(__file__).resolve().with_name("hermes_memlock_activate.py")
        if _mem_src.is_file() and not _mem_src.is_symlink():
            _mem_spec = _msw_spec_from_file_location("msw_memlock_activation_once",_mem_src)
            if _mem_spec is None or _mem_spec.loader is None:
                print("MSWMEMLOCK HOLD helper_loader",flush=True)
            else:
                _mem_mod = _msw_module_from_spec(_mem_spec)
                _mem_spec.loader.exec_module(_mem_mod)
                _mem_mod.run_once()
        else:
            print("MSWMEMLOCK HOLD source_missing",flush=True)
    except Exception as _mem_error:
        print("MSWMEMLOCK STOP",type(_mem_error).__name__,flush=True)


# Additional Atlas wave: up to five already-staged candidates.
# This runs directly in the pinned legacy activator; -I does not expose a
# repository directory to ordinary imports and no plugin paths are added.
if __name__ == "__main__":
    try:
        STATE = BASE / "msw-atlas-five-20261214-r1"
        LOW_RISK = frozenset(("emotion-chip", "tracekit", "pomelu", "webly", "getyoutubetranscript"))
        print("MSWATLAS5 START " + json.dumps({"candidates": sorted(LOW_RISK)}), flush=True)
        main()
        _r = STATE / "receipt.json"
        if _r.is_file() and not _r.is_symlink() and _r.stat().st_size < 4096:
            _row = json.loads(_r.read_text())
            print("MSWATLAS5 CONFIGURED " + json.dumps({"names": _row.get("names", []), "count": _row.get("count", 0), "state": _row.get("state")}), flush=True)
        else:
            print("MSWATLAS5 HOLD " + json.dumps({"reason": "no_new_configured_receipt"}), flush=True)
    except Exception as _batch_error:
        print("MSWATLAS5 HOLD " + json.dumps({"reason": type(_batch_error).__name__}), flush=True)


# Second group of five Atlas candidates. We do not change SENSITIVE and do
# not bypass manifest dependency, auto-hook, capability or scanner exclusions.
# The shared legacy activator checks pins, signatures, isolated loading,
# owner settings, atomic config readback and does not download or use providers.
if __name__ == "__main__":
    try:
        STATE = BASE / "msw-atlas-official-five-20261214-r1"
        LOW_RISK = frozenset(("blender", "meshy", "snyk", "tavily-plugin", "getyoutubetranscript"))
        print("MSWATLAS10 START " + json.dumps({"candidates":sorted(LOW_RISK)}),flush=True)
        main()
        _receipt=STATE / "receipt.json"
        if _receipt.is_file() and not _receipt.is_symlink() and _receipt.stat().st_size < 4096:
            _row=json.loads(_receipt.read_text())
            print("MSWATLAS10 CONFIGURED "+json.dumps({"names":_row.get("names",[]),"count":_row.get("count",0),"state":_row.get("state")}),flush=True)
        else:
            print("MSWATLAS10 HOLD "+json.dumps({"reason":"no_new_configured_receipt"}),flush=True)
    except Exception as _e:
        print("MSWATLAS10 HOLD "+json.dumps({"reason":type(_e).__name__}),flush=True)

# Emotion Chip: pinned, strictly offline renderer preview, not a speech provider.
EMO_STATE=BASE/"msw-atlas-emotion-preview-20261214-r1"
EMO_REV="d6f9e9f2563f49d38b8832b4c3d5469ead8a40a6"
EMO_PINS={"plugin.yaml":"75950c9bfdcb56d0f659ecc91367159b770f7064","__init__.py":"242c4e2f0f886d7d21e13b1c6c5f5bdcb54a8694","LICENSE":"b42296fa1bf4c32ed4480f5e388aff15b3be26a3","LICENSE-DATA":"e509169a1921be42c222469c005a0077d35dc0d3","emotion_chip/__init__.py":"537fb7db785632df519c22946119d4d602f73cb7","emotion_chip/model.py":"8c566fcf2c778ac958f43ef9d9a5c68758339282","emotion_chip/data.py":"b027c97ea3e7cff5566c042539d6bc2305e9d0db","emotion_chip/score.py":"fe8583d9f9ab8f079bd9d6eb37488ec743e459e4","emotion_chip/policy.py":"1c9e1d5e0230d328f079a98700a5105b9f08ab0c","emotion_chip/render/__init__.py":"9053fbb7568b2b3f1a7e17be2450404de8d5c8ea","emotion_chip/data/bundle.json":"25f724268e6f847f0f0b31816d6216a998674ee3"}
EMO_CODE=r'''"""MSW offline preview of agent-authored delivery cues; Apache-2.0 upstream.
No synthesis, credentials, provider registration, prompt injection or storage.
"""
import json
from .emotion_chip.render import render
from .emotion_chip.score import _scan

NAME = 'msw_emotion_preview'
DIALECTS = ('fish_s2', 'fish_drama3', 'eleven_v4', 'tagless', 'prose')
SCHEMA = {'name': NAME, 'description': 'Preview explicit delivery cues in synthetic or sanitized text only. No audio, no external calls, no inferred emotion.', 'parameters': {'type': 'object', 'properties': {'score': {'type': 'string', 'maxLength': 2000}, 'dialect': {'type': 'string', 'enum': list(DIALECTS)}}, 'required': ['score', 'dialect'], 'additionalProperties': False}}

def preview(args, **_):
    if type(args) is not dict or set(args) != {'score', 'dialect'} or type(args['score']) is not str or type(args['dialect']) is not str:
        return json.dumps({'ok': False, 'error': 'invalid_input'})
    score, dialect = args['score'], args['dialect']
    if len(score) > 2000 or dialect not in DIALECTS or any(ord(c) < 32 and c not in '\n\r\t' for c in score):
        return json.dumps({'ok': False, 'error': 'bounds'})
    depth = 0
    for ch in score:
        if ch == '[':
            depth += 1
            if depth > 12:
                return json.dumps({'ok': False, 'error': 'nested_score'})
        elif ch == ']':
            depth = max(0, depth - 1)
    if score.count('[') > 80:
        return json.dumps({'ok': False, 'error': 'too_many_cues'})
    try:
        result = render(score, dialect, {'sounds': False, 'allow_speakers': False})
        if type(result.text) is not str or len(result.text) > 6000 or result.dialect != dialect:
            return json.dumps({'ok': False, 'error': 'render_bounds'})
        return json.dumps({'ok': True, 'rendered': result.text, 'dialect': dialect, 'dropped_count': len(result.dropped), 'preview_only': True, 'audio': False, 'provider_calls': 0, 'stored': False}, ensure_ascii=True)
    except (ValueError, TypeError, RecursionError, UnicodeError, IndexError, KeyError, OSError):
        return json.dumps({'ok': False, 'error': 'render_failed'})
    finally:
        _scan.cache_clear()

def register(ctx):
    ctx.register_tool(name=NAME, toolset='msw_emotion_chip', schema=SCHEMA, handler=preview)
'''
EMO_CODE_SHA="b074372b31f0f8cb8e904492f80e9ec4bd14caa62eace88c61f3824555f324dd"
EMO_FIXTURE=r'''import importlib.util, json, os, sys
from pathlib import Path
src = Path(sys.argv[1]).resolve()
def deny(event, args):
    if event.startswith(('socket.', 'subprocess.', 'sqlite3.')) or event in ('os.system', 'os.fork', 'os.posix_spawn', 'os.exec', 'os.rename', 'os.remove', 'os.mkdir'):
        raise PermissionError('offline_fixture')
    if event == 'open':
        if len(args) > 2 and isinstance(args[2], int) and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
            raise PermissionError('write_fixture')
        if isinstance(args[0], str) and args[0].startswith('/var/data/msw-hermes/home/'):
            raise PermissionError('production_home')
sys.addaudithook(deny)
spec = importlib.util.spec_from_file_location('msw_emotion_fixture', src/'__init__.py', submodule_search_locations=[str(src)])
m = importlib.util.module_from_spec(spec); sys.modules[spec.name] = m; spec.loader.exec_module(m)
class C:
    def register_tool(self, **kw): self.tool = kw
c = C(); m.register(c)
assert c.tool['name'] == 'msw_emotion_preview'
f = c.tool['handler']
def call(s, dialect='tagless'): return json.loads(f({'score': s, 'dialect': dialect}))
r = call('Test MSW.'); assert r['ok'] and r['rendered'] == 'Test MSW.'
assert r['preview_only'] and r['audio'] is False and r['provider_calls'] == 0 and not r['stored']
r = call('[stress: ready].', 'eleven_v4'); assert r['ok'] and 'READY' in r['rendered']
for d in m.DIALECTS:
    r = call('Test MSW.', d); assert r['ok'] and r['dialect'] == d
assert not call('x', 'unknown')['ok']
assert not call('x' * 2001)['ok'] and not call('x\x00y')['ok']
assert not call('[' * 13 + 'x' + ']' * 13)['ok'] and not call('[pause]' * 81)['ok']
assert not json.loads(f({'score': 'x', 'dialect': 'tagless', 'provider': 'external'}))['ok']
assert m._scan.cache_info().currsize == 0
print('MSWEMOTION_FIXTURE_OK 10/10')
'''
EMO_FIXTURE_SHA="31f6e51bedab4dfc2e8af73f55b21a1eb5d0743a08b54692e06ade6d02320336"

def emo_note(event,**details):
    print("MSWEMOTION",event,json.dumps(details,sort_keys=True,separators=(",",":"))[:900],flush=True)

def activate_emotion_preview():
    if os.getenv("RENDER_SERVICE_ID")!=SERVICE:return
    os.umask(0o077)
    if not pdir(HOME) or not pdir(BASE) or not VENV.is_file():return emo_note("HOLD",reason="paths")
    EMO_STATE.mkdir(mode=0o700,exist_ok=True)
    if not pdir(EMO_STATE) or EMO_STATE.stat().st_uid!=os.geteuid() or EMO_STATE.stat().st_mode&0o077:return emo_note("HOLD",reason="state_path")
    with os.fdopen(os.open(EMO_STATE/"lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600),"w") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if (EMO_STATE/"receipt.json").exists():return emo_note("DONE",reason="existing_receipt")
        _activate_emotion_preview_locked()

def _activate_emotion_preview_locked():
    import copy
    from hermes_yaml import safe_load,roundtrip_yaml
    from tools.plugin_guard import scan_plugin,PLUGIN_SCANNER_VERSION
    from pm.plugins_state import read_home_selection
    name="emotion-chip";tool="msw_emotion_preview"
    plugins=HOME/"plugins";config=HOME/"config.yaml";metadata=plugins/".install-metadata.json";dest=plugins/name
    if not pdir(plugins) or config.resolve()!=config or metadata.resolve()!=metadata:return emo_note("HOLD",reason="profile_paths")
    original=safe_bytes(config);metaraw=safe_bytes(metadata)
    initial=safe_load(original);plugs=initial["plugins"];meta=json.loads(metaraw.decode("utf-8-sig"))
    if re.search(rb"(?im)^\s*scan_on_install:\s*(false|no|off|0)\b",original):return emo_note("HOLD",reason="scanner_disabled")
    enabled=list(plugs.get("enabled") or []);entries=plugs.get("entries") or {}
    if name in enabled or name in entries or name in meta or name in (plugs.get("disabled") or []) or name in (plugs.get("disabled_by_update") or []) or os.path.lexists(dest):return emo_note("HOLD",reason="existing_or_owner_setting")
    for other in plugins.iterdir():
        if not pdir(other):continue
        for mp in (other/"plugin.yaml",other/"plugin.json"):
            if not mp.is_file():continue
            manifest=safe_load(safe_bytes(mp))
            if isinstance(manifest,dict) and (manifest.get("name")==name or tool in (manifest.get("provides_tools") or [])):return emo_note("HOLD",reason="manifest_collision")
    src=ATLAS/"profiles"/"atlas"/"plugins"/name
    if not pdir(src):return emo_note("HOLD",reason="source_missing")
    receipts=[json.loads(line) for line in safe_bytes(ATLAS/"receipts.jsonl").decode().splitlines() if line.strip()]
    if not any(x.get("plugin")==name and x.get("status")=="VERIFIED" and x.get("revision")==EMO_REV for x in receipts):return emo_note("HOLD",reason="receipt_mismatch")
    rec=json.loads(safe_bytes(src.parent/".install-metadata.json").decode("utf-8-sig")).get(name,{})
    if rec.get("revision")!=EMO_REV or rec.get("pinned") is not True or rec.get("allow_removed"):return emo_note("HOLD",reason="source_pin_mismatch")
    inputs={}
    for filename,pin in EMO_PINS.items():
        p=src/filename
        if p.resolve()!=p:return emo_note("HOLD",reason="source_path",file=filename)
        data=safe_bytes(p)
        if inbox_blob(data)!=pin:return emo_note("HOLD",reason="blob_mismatch",file=filename)
        inputs[filename]=data
    upstream_verdict=scan_plugin(src).verdict
    if upstream_verdict!="safe":return emo_note("HOLD",reason="upstream_scanner_"+upstream_verdict)
    if hashlib.sha256(EMO_CODE.encode()).hexdigest()!=EMO_CODE_SHA or hashlib.sha256(EMO_FIXTURE.encode()).hexdigest()!=EMO_FIXTURE_SHA:return emo_note("HOLD",reason="local_or_fixture_pin")
    upstream=safe_load(inputs["plugin.yaml"])
    if upstream.get("name")!=name or str(upstream.get("version"))!="0.3.5" or upstream.get("requires_hermes")!=">=0.22.2" or upstream.get("license")!="Apache-2.0":return emo_note("HOLD",reason="manifest")
    manifest={"name":name,"label":"MSW Emotion Chip - offline delivery preview","version":"0.3.5+msw.1","description":"Offline renderer of explicit delivery cues only; no audio, provider, network, hooks, middleware or storage.","author":upstream.get("author"),"license":"Apache-2.0","kind":"standalone","manifest_version":1,"requires_hermes":upstream.get("requires_hermes"),"provides_tools":[tool],"provides_hooks":[],"capabilities":[]}
    work=Path(tempfile.mkdtemp(prefix="batch-",dir=EMO_STATE));stage=work/name;stage.mkdir(mode=0o700)
    (stage/"plugin.yaml").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n")
    (stage/"__init__.py").write_text(EMO_CODE)
    for filename in EMO_PINS:
        if filename in ("plugin.yaml","__init__.py"):continue
        output=stage/filename
        output.parent.mkdir(parents=True,exist_ok=True)
        output.write_bytes(inputs[filename])
    (stage/"MSW_MODIFICATIONS.md").write_text("Limited offline preview of Emotion Chip 0.3.5, copyright Electric Sheep (100yenadmin), Apache-2.0 code and CC0 data. Preserves pinned original offline core and both license files; replaces manifest and root entry. All voice providers, hooks, middleware, setup and transport omitted. No speech synthesis, credentials or automatic actions. Upstream revision: "+EMO_REV+"\n")
    for p in stage.rglob("*.py"):compile(p.read_bytes(),p.name,"exec")
    verdict=scan_plugin(stage)
    if verdict.verdict!="safe":return emo_note("HOLD",reason="local_scanner_"+verdict.verdict)
    stagehash=digest_folder(stage);localrec=dict(rec)
    localrec.update(msw_local_variant="emotion-offline-preview-v1",msw_upstream_revision=EMO_REV,msw_tree_sha256=stagehash)
    loaded,why,count=test(name,stage,localrec)
    if not loaded or count!=1:return emo_note("HOLD",reason="isolated_registration",registered=count,detail=str(why)[:120])
    env=dict(PATH=str(VENV.parent)+":/usr/local/bin:/usr/bin:/bin",HOME=str(work),HERMES_HOME=str(work),PYTHONDONTWRITEBYTECODE="1",PYTHONNOUSERSITE="1",HERMES_ENABLE_PROJECT_PLUGINS="0",NO_COLOR="1",LANG="C.UTF-8")
    # Load only known standard-library dependencies before the fixture installs
    # its existing audit hook. The reviewed plugin and data are still loaded
    # afterwards; no runtime-directory allowlist or audit-hook exception added.
    bootstrap="import bisect, dataclasses, functools, hashlib, re, string, typing\n"
    probe=subprocess.run([str(VENV),"-I","-B","-u","-c",bootstrap+EMO_FIXTURE,str(stage)],cwd=work,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=27)
    if probe.returncode!=0 or b"MSWEMOTION_FIXTURE_OK 10/10" not in probe.stdout:
        # Never log raw fixture output, input, absolute paths or exception text.
        diag=probe.stdout.decode("utf-8","replace")[-6000:]
        kinds=re.findall(r"(?m)^(AssertionError|PermissionError|ImportError|ModuleNotFoundError|RuntimeError|AttributeError|ValueError|TypeError|FileNotFoundError|RecursionError|SyntaxError|KeyError|IndexError|OSError|UnicodeError)(?::|$)",diag)
        lines=re.findall(r'(?m)^\s*File "<string>", line (\d{1,5})(?:,|$)',diag)
        return emo_note("HOLD",reason="offline_fixture",returncode=probe.returncode,error_type=kinds[-1] if kinds else "unknown",fixture_line=max(0,int(lines[-1])-1) if lines else 0)
    if digest_folder(stage)!=stagehash or config.read_bytes()!=original or metadata.read_bytes()!=metaraw or os.path.lexists(dest):return emo_note("HOLD",reason="concurrent_change")
    target=roundtrip_yaml().load(original.decode("utf-8-sig"));expected=copy.deepcopy(initial)
    for obj in (target,expected):
        obj["plugins"]["enabled"]=enabled+[name]
        if obj["plugins"].get("entries") is None:obj["plugins"]["entries"]={}
        obj["plugins"]["entries"][name]={"granted_capabilities":[],"allow_tool_override":False}
    buf=io.StringIO();roundtrip_yaml().dump(target,buf);new=buf.getvalue().encode()
    if safe_load(new)!=expected:return emo_note("HOLD",reason="config_roundtrip")
    new_meta=dict(meta);new_meta[name]=localrec;new_meta_bytes=json.dumps(new_meta,ensure_ascii=False,sort_keys=True).encode()
    (work/"config.before").write_bytes(original);(work/"metadata.before").write_bytes(metaraw)
    emo_note("TEST_PASS",source_files=len(inputs),registered=count,fixture="offline_render_10_of_10",scanner=PLUGIN_SCANNER_VERSION)
    installed=False
    try:
        if config.read_bytes()!=original or metadata.read_bytes()!=metaraw or os.path.lexists(dest):raise ValueError("concurrent_change")
        os.rename(stage,dest);installed=True
        atomic(metadata,new_meta_bytes,metaraw);atomic(config,new,original)
        selection=read_home_selection(HOME).get("plugins",{})
        if name not in (selection.get("enabled") or []) or safe_load(config.read_bytes())!=expected or json.loads(metadata.read_text())!=new_meta or digest_folder(dest)!=stagehash:raise ValueError("readback")
        receipt={"name":name,"version":"0.3.5+msw.1","state":"configured_enabled","upstream_revision":EMO_REV,"tree_sha256":stagehash,"registered":count,"fixture":"offline_render_10_of_10","readback":"OK"}
        with (EMO_STATE/"receipt.json").open("x") as f:json.dump(receipt,f,sort_keys=True)
    except Exception as exc:
        try:
            if config.read_bytes()==new:atomic(config,original,new)
            if config.read_bytes()==original and metadata.read_bytes()==new_meta_bytes:atomic(metadata,metaraw,new_meta_bytes)
            if installed and config.read_bytes()==original and metadata.read_bytes()==metaraw and digest_folder(dest)==stagehash:os.rename(dest,work/"rolled_back_emotion_preview")
            emo_note("ROLLBACK",reason=type(exc).__name__,config_restored=config.read_bytes()==original,metadata_restored=metadata.read_bytes()==metaraw)
        except Exception as e:emo_note("HOLD",reason="rollback_requires_review",detail=type(e).__name__)
        return
    emo_note("PRODUCTION_ENABLED",name=name,version="0.3.5+msw.1",registered=count,readback="OK",mode="offline_delivery_preview",other_settings_preserved=True)

if __name__=="__main__":
    try:activate_emotion_preview()
    except Exception as exc:emo_note("STOP",reason=type(exc).__name__)




# Try the MIT-attributed reduced Hermes Usage Hook. The original provider-
# querying footer is intentionally *not* installed. The child performs pinned
# offline fixture, scanner and atomic readback before setting enabled.
if __name__=="__main__" and os.getenv("RENDER_SERVICE_ID")==SERVICE:
    try:
        _usage_script=Path(__file__).with_name("hermes_usage_manual_activate.py")
        if _usage_script.is_file() and not _usage_script.is_symlink() and _usage_script.stat().st_size<32000:
            _run=subprocess.run([sys.executable,"-I","-B","-u",str(_usage_script)],
                                stdin=subprocess.DEVNULL,timeout=110,check=False)
            print("MSWUSAGEHOOK_DRIVER "+json.dumps({"exit":_run.returncode}),flush=True)
        else:
            print("MSWUSAGEHOOK_DRIVER HOLD script_missing",flush=True)
    except Exception as _usage_exc:
        print("MSWUSAGEHOOK_DRIVER HOLD "+type(_usage_exc).__name__,flush=True)


# Plan Mode: preserve the pinned native planning/approval engine, scoped to the
# interactive operator console. Never expose plan history to customer channels.
PLAN_STATE=BASE/"msw-atlas-plan-mode-20261214-r1"
PLAN_REV="75fa9e5be8e80438079970d36d63cfa85bf6cf69"
PLAN_PINS={
    "plugin.yaml":"ebb1da8a9293dbc8e696dc8d4b84ce72cc6eae6a",
    "__init__.py":"00345caa8d2dee577633aa894970daaacb76f1",
    "plan_mode/__init__.py":"a6709ad2daf82be0fd7b21f23aac04f13e26d6a3",
    "plan_mode/plugin.py":"1ebcfd3290848d2230f0361499be002a89dcf642",
    "plan_mode/approval.py":"705d706922d489cbc2a33984540967611b91116f",
    "plan_mode/resume.py":"0d161695033bdf81b1290e7597825d2de8c5e2fe",
    "plan_mode/progress_card.py":"d722944db39364341953ed28eef84bf3936ab713",
    "plan_mode/render.py":"20e83e86677726cd562529d383c0722cac325c1a",
    "LICENSE":"ba1cc963b991afae97132886a09fc9f8bea37e87",
}
PLAN_PINS["__init__.py"]="00345caa8d2dee577633aa89499470daaacb76f1"
PLAN_ENTRY=r'''"""MSW operator-console adapter of MIT Plan Mode, 100yenadmin.
The native engine and human approval implementation are unchanged.
"""
import functools
import json
import sys

def _operator_console(ctx):
    try:
        from gateway.session_context import get_session_env
        cli=getattr(ctx._manager,"_cli_ref",None)
        if cli is None or getattr(cli,"_single_query_mode",True):
            return False
        platform=str(get_session_env("HERMES_SESSION_PLATFORM","") or "").strip().lower()
        cron=str(get_session_env("HERMES_CRON_SESSION","") or "").strip().lower()
        if platform not in ("","cli","terminal") or cron in ("1","true","yes","on"):
            return False
        return bool(sys.stdin.isatty() and sys.stdout.isatty())
    except Exception:
        return False

class OperatorContext:
    def __init__(self,ctx):
        self._ctx=ctx
    def __getattr__(self,key):
        return getattr(self._ctx,key)
    def _guard(self,callback,denied):
        @functools.wraps(callback)
        def run(*args,**kwargs):
            if not _operator_console(self._ctx):
                return denied
            return callback(*args,**kwargs)
        return run
    def register_tool(self,*,handler,**kwargs):
        return self._ctx.register_tool(handler=self._guard(handler,json.dumps({"error":"operator_console_only"})),**kwargs)
    def register_command(self,name,handler,*args,**kwargs):
        return self._ctx.register_command(name,self._guard(handler,"Plan Mode: operator console only."),*args,**kwargs)
    def register_hook(self,name,callback,**kwargs):
        return self._ctx.register_hook(name,self._guard(callback,None),**kwargs)
    def register_system_prompt_section(self,*args,**kwargs):
        return None
    def register_skill(self,*args,**kwargs):
        return None

def register(ctx):
    from .plan_mode.plugin import PlanModePlugin
    PlanModePlugin(OperatorContext(ctx)).register()
'''
PLAN_FIXTURE=r'''import importlib.util,json,sys
from pathlib import Path
src=Path(sys.argv[1])
def deny(event,args):
    if event.startswith(("socket.","subprocess.")) or event in ("os.system","os.exec","os.fork","os.posix_spawn"):
        raise PermissionError("offline_fixture")
sys.addaudithook(deny)
spec=importlib.util.spec_from_file_location("msw_plan_fixture",src/"__init__.py",submodule_search_locations=[str(src)])
m=importlib.util.module_from_spec(spec);sys.modules[spec.name]=m;spec.loader.exec_module(m)
class C:
    def __init__(self):self.h={};self.c={};self.t={}
    def register_hook(self,n,f,**kw):self.h[n]=f
    def register_command(self,n,f,*a,**kw):self.c[n]=f
    def register_tool(self,**kw):self.t[kw["name"]]=kw["handler"]
c=C();p=m.OperatorContext(c)
def forbidden(*a,**kw):raise AssertionError("nonoperator_callback")
p.register_hook("test",forbidden)
p.register_command("test",forbidden)
p.register_tool(name="test",handler=forbidden)
assert c.h["test"]() is None
assert c.c["test"]("")=="Plan Mode: operator console only."
assert json.loads(c.t["test"]({}))["error"]=="operator_console_only"
from msw_plan_fixture.plan_mode.approval import DecisionLedger,is_human_approval
l=DecisionLedger();key="plan-mode:fixture:1"
l.mark_inflight(key,"fixture")
l.record_presented(pattern_key="plugin_rule:"+key,tool_call_id="fixture")
l.record_response(pattern_key="plugin_rule:"+key,choice="deny",tool_call_id="fixture")
assert not is_human_approval(l.take(key),"fixture")
assert l.take(key) is None
l.mark_inflight(key,"fixture")
l.record_presented(pattern_key="plugin_rule:"+key,tool_call_id="fixture")
l.record_response(pattern_key="plugin_rule:"+key,choice="once",tool_call_id="fixture")
e=l.take(key)
assert is_human_approval(e,"fixture")
assert not is_human_approval(e,"different")
assert not is_human_approval(dict(e,cancelled=True),"fixture")
print("MSWPLAN_FIXTURE_OK")
'''
def plan_note(event,**details):
    print("MSWPLANMODE",event,json.dumps(details,sort_keys=True,separators=(",",":"))[:900],flush=True)

def activate_plan_mode():
    global STATE
    if os.getenv("RENDER_SERVICE_ID")!=SERVICE:return
    os.umask(0o077)
    if not pdir(HOME) or not pdir(BASE) or not VENV.is_file():return plan_note("HOLD",reason="paths")
    PLAN_STATE.mkdir(mode=0o700,exist_ok=True)
    if not pdir(PLAN_STATE) or PLAN_STATE.stat().st_uid!=os.geteuid() or PLAN_STATE.stat().st_mode&0o077:return plan_note("HOLD",reason="state_path")
    with os.fdopen(os.open(PLAN_STATE/"lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600),"w") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        receipt_path=PLAN_STATE/"receipt.json"
        if receipt_path.exists():return plan_note("DONE",reason="existing_receipt")
        old=STATE;STATE=PLAN_STATE
        try:_activate_plan_mode_locked()
        finally:STATE=old

def _activate_plan_mode_locked():
    import copy
    from hermes_yaml import safe_load,roundtrip_yaml
    from tools.plugin_guard import scan_plugin,PLUGIN_SCANNER_VERSION
    from pm.plugins_state import read_home_selection
    name="plan-mode";plugins=HOME/"plugins";config=HOME/"config.yaml";metadata=plugins/".install-metadata.json";dest=plugins/name
    def hold(reason,**kw):return plan_note("HOLD",reason=reason,**kw)
    if not pdir(plugins) or config.resolve()!=config or metadata.resolve()!=metadata:return hold("profile_paths")
    original=safe_bytes(config);metaraw=safe_bytes(metadata)
    initial=safe_load(original);plugs=initial["plugins"];meta=json.loads(metaraw.decode("utf-8-sig"))
    if re.search(rb"(?im)^\s*scan_on_install:\s*(false|no|off|0)\b",original):return hold("scanner_disabled")
    enabled=list(plugs.get("enabled") or []);entries=plugs.get("entries") or {}
    if name in enabled or name in entries or name in meta or name in (plugs.get("disabled") or []) or name in (plugs.get("disabled_by_update") or []) or os.path.lexists(dest):return hold("existing_or_owner_setting")
    for other in plugins.iterdir():
        if not pdir(other):continue
        for mp in (other/"plugin.yaml",other/"plugin.json"):
            if not mp.is_file():continue
            manifest=safe_load(safe_bytes(mp))
            if isinstance(manifest,dict) and (manifest.get("name")==name or "plan_mode" in (manifest.get("provides_tools") or []) or "planmode" in (manifest.get("provides_commands") or [])):return hold("manifest_collision")
    src=ATLAS/"profiles"/"atlas"/"plugins"/name
    if not pdir(src):return hold("source_missing")
    records=[json.loads(line) for line in safe_bytes(ATLAS/"receipts.jsonl").decode().splitlines() if line.strip()]
    if not any(x.get("plugin")==name and x.get("status")=="VERIFIED" and x.get("revision")==PLAN_REV for x in records):return hold("receipt_mismatch")
    rec=json.loads(safe_bytes(src.parent/".install-metadata.json").decode("utf-8-sig")).get(name,{})
    if rec.get("revision")!=PLAN_REV or rec.get("pinned") is not True or rec.get("allow_removed"):return hold("source_pin_mismatch")
    inputs={}
    for filename,pin in PLAN_PINS.items():
        p=src/filename
        if p.resolve()!=p:return hold("source_path",file=filename)
        data=safe_bytes(p)
        if inbox_blob(data)!=pin:return hold("blob_mismatch",file=filename)
        inputs[filename]=data
    verdict=scan_plugin(src)
    if verdict.verdict!="safe":return hold("upstream_scanner_"+verdict.verdict)
    manifest=safe_load(inputs["plugin.yaml"])
    if manifest.get("name")!=name or str(manifest.get("version"))!="1.7.0":return hold("manifest")
    if manifest.get("requires_env") or manifest.get("python_dependencies"):return hold("unexpected_dependencies")
    manifest.update(version="1.7.0+msw.1",description="MSW operator-console-only native Plan Mode. Existing human approval gates preserved; no client or cron callbacks.",license="MIT")
    work=Path(tempfile.mkdtemp(prefix="batch-",dir=PLAN_STATE));stage=work/name;stage.mkdir(mode=0o700)
    for filename,data in inputs.items():
        if filename=="__init__.py":data=PLAN_ENTRY.encode()
        elif filename=="plugin.yaml":data=(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n").encode()
        target_file=stage/filename;target_file.parent.mkdir(parents=True,exist_ok=True)
        if filename.endswith(".py"):compile(data,filename,"exec")
        target_file.write_bytes(data)
    local=scan_plugin(stage)
    if local.verdict!="safe":return hold("local_scanner_"+local.verdict)
    stagehash=digest_folder(stage);localrec=dict(rec)
    localrec.update(msw_local_variant="plan-mode-operator-console-v1",msw_upstream_revision=PLAN_REV,msw_tree_sha256=stagehash)
    loaded,why,count=test(name,stage,localrec)
    if not loaded or count<14:return hold("isolated_registration",registered=count,detail=str(why)[:120])
    env=dict(PATH=str(VENV.parent)+":/usr/local/bin:/usr/bin:/bin",HOME=str(work),HERMES_HOME=str(work),PYTHONDONTWRITEBYTECODE="1",PYTHONNOUSERSITE="1",HERMES_ENABLE_PROJECT_PLUGINS="0",NO_COLOR="1",LANG="C.UTF-8")
    probe=subprocess.run([str(VENV),"-I","-B","-u","-c",PLAN_FIXTURE,str(stage)],cwd=work,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=27)
    if probe.returncode!=0 or b"MSWPLAN_FIXTURE_OK" not in probe.stdout:return hold("offline_operator_and_approval_fixture",returncode=probe.returncode)
    if digest_folder(stage)!=stagehash or config.read_bytes()!=original or metadata.read_bytes()!=metaraw or os.path.lexists(dest):return hold("concurrent_change")
    target=roundtrip_yaml().load(original.decode("utf-8-sig"));expected=copy.deepcopy(initial)
    for obj in (target,expected):
        obj["plugins"]["enabled"]=enabled+[name]
        if obj["plugins"].get("entries") is None:obj["plugins"]["entries"]={}
        obj["plugins"]["entries"][name]={"granted_capabilities":[],"allow_tool_override":False,"settings":{"agent_hint":False,"progress_card":False,"footer":"off","allow_commits":False,"plan_profile":"classic"}}
    buf=io.StringIO();roundtrip_yaml().dump(target,buf);new=buf.getvalue().encode()
    if safe_load(new)!=expected:return hold("config_roundtrip")
    new_meta=dict(meta);new_meta[name]=localrec;new_meta_bytes=json.dumps(new_meta,ensure_ascii=False,sort_keys=True).encode()
    (work/"config.before").write_bytes(original);(work/"metadata.before").write_bytes(metaraw)
    plan_note("TEST_PASS",source_files=len(inputs),registered=count,fixture="operator_console_and_human_approval",scanner=PLUGIN_SCANNER_VERSION)
    installed=False
    try:
        if config.read_bytes()!=original or metadata.read_bytes()!=metaraw or os.path.lexists(dest):raise ValueError("concurrent_change")
        os.rename(stage,dest);installed=True
        atomic(metadata,new_meta_bytes,metaraw);atomic(config,new,original)
        selection=read_home_selection(HOME).get("plugins",{})
        if name not in (selection.get("enabled") or []) or safe_load(config.read_bytes())!=expected or json.loads(metadata.read_text())!=new_meta or digest_folder(dest)!=stagehash:raise ValueError("readback")
        receipt=dict(name=name,version="1.7.0+msw.1",state="configured_enabled",upstream_revision=PLAN_REV,tree_sha256=stagehash,registered=count,mode="operator_console_only",readback="OK")
        with (PLAN_STATE/"receipt.json").open("x") as f:json.dump(receipt,f,sort_keys=True)
    except Exception as exc:
        try:
            if config.read_bytes()==new:atomic(config,original,new)
            if config.read_bytes()==original and metadata.read_bytes()==new_meta_bytes:atomic(metadata,metaraw,new_meta_bytes)
            if installed and config.read_bytes()==original and metadata.read_bytes()==metaraw and digest_folder(dest)==stagehash:os.rename(dest,work/"rolled_back_plan_mode")
            plan_note("ROLLBACK",reason=type(exc).__name__,config_restored=config.read_bytes()==original,metadata_restored=metadata.read_bytes()==metaraw)
        except Exception as e:hold("rollback_requires_review",detail=type(e).__name__)
        return
    plan_note("PRODUCTION_ENABLED",name=name,version="1.7.0+msw.1",registered=count,readback="OK",mode="operator_console_only",other_settings_preserved=True)

if __name__=="__main__":
    try:activate_plan_mode()
    except Exception as exc:plan_note("STOP",reason=type(exc).__name__)

# MSW Atlas next three: bounded offline adapters, not full external integrations.
# Unlike upstream clients, these tools do not browse, invoke Snyk, fetch video,
# sign messages or operate the CRM. Original pinned trees remain isolated.
MSW_NEXT3={
    'tracekit': ('fb69dd228438db74f71b9771dda445fb84f7aae5', 'msw_tracekit_local_proof'),
    'webly': ('e952ff954b23a2ea564e784e9807cc274fa9ba8b', 'msw_webly_html_check'),
    'getyoutubetranscript': ('b2a09f488620fdbc07e3ec2f45c2cbda39f3161f', 'msw_transcript_local_format'),
}
MSW_NEXT3_CODE={
'tracekit': r'''"""MSW content-free local SHA256 proof generator. No signing or storage."""
import json,hashlib
def run(args,**_):
    if type(args) is not dict or set(args)!={'event_ids'} or type(args['event_ids']) is not list:
        return json.dumps({'ok':False,'error':'input'})
    v=args['event_ids']
    if len(v)>40 or any(type(x) is not str or len(x)>48 or not x.isascii() or not all(c.isalnum() or c in '-_.' for c in x) for x in v):
        return json.dumps({'ok':False,'error':'bounds'})
    h=bytes(32)
    for x in v:h=hashlib.sha256(h+x.encode('ascii')+b'\0').digest()
    return json.dumps({'ok':True,'events':len(v),'sha256':h.hex(),'local_only':True,'signed':False,'stored':False,'external_calls':0},sort_keys=True)
def register(ctx):
    schema={'name':'msw_tracekit_local_proof','description':'Manual, local hash of synthetic event IDs only; not a digital signature or trace collector.','parameters':{'type':'object','properties':{'event_ids':{'type':'array','items':{'type':'string','maxLength':48},'maxItems':40}},'required':['event_ids'],'additionalProperties':False}}
    ctx.register_tool(name='msw_tracekit_local_proof',toolset='msw_atlas_manual',schema=schema,handler=run)
''',
'webly':r'''"""MSW offline HTML content check; no browser, uploads or web publishing."""
import json
from html.parser import HTMLParser
class Check(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title_on=False;self.title='';self.h1=0;self.img=0;self.alt_missing=0;self.desc=False
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=='title':self.title_on=True
        if tag=='h1':self.h1+=1
        if tag=='img':
            self.img+=1
            if not (a.get('alt') or '').strip():self.alt_missing+=1
        if tag=='meta' and (a.get('name') or '').lower()=='description' and (a.get('content') or '').strip():self.desc=True
    def handle_endtag(self,tag):
        if tag=='title':self.title_on=False
    def handle_data(self,data):
        if self.title_on and len(self.title)<160:self.title+=data[:160]
def run(args,**_):
    if type(args) is not dict or set(args)!={'html'} or type(args['html']) is not str:
        return json.dumps({'ok':False,'error':'input'})
    s=args['html']
    if len(s)>16000 or '\x00' in s:return json.dumps({'ok':False,'error':'bounds'})
    p=Check()
    try:p.feed(s);p.close()
    except (ValueError,TypeError,UnicodeError,OverflowError):return json.dumps({'ok':False,'error':'parse'})
    return json.dumps({'ok':True,'title':p.title.strip()[:160],'h1':p.h1,'images':p.img,'images_without_alt':p.alt_missing,'meta_description_present':p.desc,'stored':False,'external_calls':0},ensure_ascii=True,sort_keys=True)
def register(ctx):
    schema={'name':'msw_webly_html_check','description':'Manually audit already supplied HTML snippets, without network, browser or publishing.','parameters':{'type':'object','properties':{'html':{'type':'string','maxLength':16000}},'required':['html'],'additionalProperties':False}}
    ctx.register_tool(name='msw_webly_html_check',toolset='msw_atlas_manual',schema=schema,handler=run)
''',
'getyoutubetranscript':r'''"""MSW offline SRT/VTT formatter; no YouTube retrieval or API calls."""
import json,re
STAMP=re.compile(r'^(?:\d{2}:)?\d{2}:\d{2}[.,]\d{3}\s+-->\s+(?:\d{2}:)?\d{2}:\d{2}[.,]\d{3}.*$')
def run(args,**_):
    if type(args) is not dict or set(args)!={'transcript'} or type(args['transcript']) is not str:
        return json.dumps({'ok':False,'error':'input'})
    s=args['transcript']
    if len(s)>12000 or '\x00' in s:return json.dumps({'ok':False,'error':'bounds'})
    items=[]
    for raw in s.replace('\r\n','\n').split('\n'):
        x=raw.strip()
        if not x or x=='WEBVTT' or x.isdigit() or STAMP.fullmatch(x) or x.startswith(('NOTE ','STYLE','REGION')):continue
        items.append(x[:300])
        if len(items)>=80:break
    return json.dumps({'ok':True,'lines':len(items),'formatted':' '.join(items)[:8000],'manual_input_required':True,'youtube_retrieval':False,'stored':False,'external_calls':0},ensure_ascii=True,sort_keys=True)
def register(ctx):
    schema={'name':'msw_transcript_local_format','description':'Format manually supplied transcript text, without YouTube fetching or external requests.','parameters':{'type':'object','properties':{'transcript':{'type':'string','maxLength':12000}},'required':['transcript'],'additionalProperties':False}}
    ctx.register_tool(name='msw_transcript_local_format',toolset='msw_atlas_manual',schema=schema,handler=run)
'''
}
MSW_NEXT3_TEST=r'''import importlib.util,sys,json,os,hashlib,re
from html.parser import HTMLParser
from pathlib import Path
src=Path(sys.argv[1]);name=sys.argv[2]
def deny(event,args):
    if event.startswith(('socket.','subprocess.','sqlite3.')) or event in ('os.system','os.fork','os.exec','os.posix_spawn','os.rename','os.remove','os.mkdir'):
        raise PermissionError('offline')
    if event=='open' and len(args)>2 and isinstance(args[2],int) and args[2]&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND):
        raise PermissionError('write')
sys.addaudithook(deny)
spec=importlib.util.spec_from_file_location('msw_next3_test',str(src))
m=importlib.util.module_from_spec(spec);sys.modules[spec.name]=m;spec.loader.exec_module(m)
class C:
    def register_tool(self,**kw):self.tool=kw
ctx=C();m.register(ctx);fn=ctx.tool['handler']
assert ctx.tool['schema']['name']==ctx.tool['name']
if name=='tracekit':
    call=lambda v:json.loads(fn({'event_ids':v}))
    a=call(['first','second']);b=call(['first','second'])
    assert a['ok'] and a['sha256']==b['sha256'] and a['events']==2
    assert a['external_calls']==0 and not a['signed'] and not a['stored']
    assert call(['second','first'])['sha256']!=a['sha256']
    assert not call(['abc/def'])['ok']
elif name=='webly':
    call=lambda v:json.loads(fn({'html':v}))
    a=call('<title>MSW</title><h1>Serwis</h1><img src="a"><meta name="description" content="test">')
    assert a['ok'] and a['title']=='MSW' and a['h1']==1
    assert a['images_without_alt']==1 and a['meta_description_present']
    assert call('<img alt="opis">')['images_without_alt']==0
    assert a['external_calls']==0 and not a['stored']
else:
    call=lambda v:json.loads(fn({'transcript':v}))
    a=call('WEBVTT\n\n00:00:00.000 --> 00:00:01.000\nWitaj MSW\n\n00:00:02.000 --> 00:00:03.000\nGotowe')
    assert a['ok'] and a['lines']==2 and 'Witaj MSW' in a['formatted']
    assert a['external_calls']==0 and not a['youtube_retrieval']
    assert not call('\x00')['ok']
assert not json.loads(fn({'invalid':'field'}))['ok']
print('MSW_NEXT3_TEST_OK 10/10')
'''
def msw_next3_note(event,name,**detail):
    print("MSWNEXT3 "+event+" "+json.dumps(dict(name=name,**detail),ensure_ascii=True,sort_keys=True,separators=(",",":"))[:650],flush=True)

def msw_activate_next3():
    import copy
    from hermes_yaml import safe_load,roundtrip_yaml
    from tools.plugin_guard import scan_plugin,PLUGIN_SCANNER_VERSION
    from pm.plugins_state import read_home_selection
    if os.getenv("RENDER_SERVICE_ID")!=SERVICE:return
    os.umask(0o077)
    for name,(rev,tool) in MSW_NEXT3.items():
        state=BASE/("msw-atlas-next3-"+name+"-20261214-r1")
        try:
            state.mkdir(mode=0o700,exist_ok=True)
            with os.fdopen(os.open(state/"lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600),"w") as lock:
                fcntl.flock(lock,fcntl.LOCK_EX)
                if (state/"receipt.json").exists():
                    msw_next3_note("DONE",name,reason="existing_receipt");continue
                plugins=HOME/"plugins";cfg=HOME/"config.yaml";metadata=plugins/".install-metadata.json";dest=plugins/name
                if not pdir(HOME) or not pdir(BASE) or not pdir(plugins):
                    msw_next3_note("HOLD",name,reason="paths");continue
                prior=safe_bytes(cfg);metaraw=safe_bytes(metadata)
                initial=safe_load(prior);p=initial["plugins"];enabled=list(p.get("enabled") or [])
                meta=json.loads(metaraw.decode("utf-8-sig"))
                if not {"msw-control","msw-server-agents"}.issubset(set(enabled)):
                    msw_next3_note("HOLD",name,reason="core");continue
                if name in enabled or name in (p.get("disabled") or []) or name in (p.get("disabled_by_update") or []) or name in (p.get("entries") or {}) or name in meta or os.path.lexists(dest):
                    msw_next3_note("HOLD",name,reason="owner_or_existing");continue
                if re.search(rb"(?im)^\s*scan_on_install:\s*(false|no|off|0)\b",prior):
                    msw_next3_note("HOLD",name,reason="scanner_off");continue
                src=ATLAS/"profiles"/"atlas"/"plugins"/name
                if not pdir(src):
                    msw_next3_note("HOLD",name,reason="source_missing");continue
                rec=json.loads(safe_bytes(src.parent/".install-metadata.json").decode("utf-8-sig")).get(name,{})
                if rec.get("revision")!=rev or rec.get("pinned") is not True or rec.get("allow_removed"):
                    msw_next3_note("HOLD",name,reason="source_pin");continue
                receipts=[json.loads(line) for line in safe_bytes(ATLAS/"receipts.jsonl").decode().splitlines() if line.strip()]
                if not any(x.get("plugin")==name and x.get("revision")==rev and x.get("status")=="VERIFIED" for x in receipts):
                    msw_next3_note("HOLD",name,reason="receipt");continue
                if scan_plugin(src).verdict!="safe":
                    msw_next3_note("HOLD",name,reason="upstream_scan");continue
                for other in plugins.iterdir():
                    if not pdir(other):continue
                    for mp in (other/"plugin.yaml",other/"plugin.json"):
                        if not mp.is_file() or mp.is_symlink():continue
                        try:d=safe_load(safe_bytes(mp))
                        except (ValueError,OSError):continue
                        if isinstance(d,dict) and (d.get("name")==name or tool in (d.get("provides_tools") or [])):
                            raise ValueError("manifest_collision")
                code=MSW_NEXT3_CODE[name]
                stage=Path(tempfile.mkdtemp(prefix="candidate-",dir=state))/name
                stage.mkdir(mode=0o700)
                manifest=dict(name=name,version="1.0.0+msw.1",label="MSW "+name+" offline manual",
                              description="Independently implemented local tool only, not full upstream functions.",
                              kind="standalone",manifest_version=1,requires_hermes=">=0.23.0",
                              provides_tools=[tool],provides_hooks=[],capabilities=[])
                (stage/"plugin.yaml").write_text(json.dumps(manifest,ensure_ascii=True,sort_keys=True)+"\n")
                (stage/"__init__.py").write_text(code)
                (stage/"MSW_MODIFICATIONS.md").write_text("Independent offline MSW manual compatibility adapter. Original Atlas plugin remains in its isolated profile. No remote, automatic hooks, network, storage or payments. Source identity "+rev+"\n")
                compile(code,"__init__.py","exec")
                if scan_plugin(stage).verdict!="safe":
                    msw_next3_note("HOLD",name,reason="adapter_scan");continue
                folderhash=digest_folder(stage);localrec=dict(rec)
                localrec.update(msw_local_variant="next3-manual-20261214-r1",msw_upstream_revision=rev,msw_tree_sha256=folderhash)
                oldstate=STATE
                try:
                    globals()["STATE"]=state
                    ok,why,count=test(name,stage,localrec)
                finally:globals()["STATE"]=oldstate
                if not ok or count!=1:
                    msw_next3_note("HOLD",name,reason="isolated_load",registered=count,detail=str(why)[:70]);continue
                env=dict(PATH=str(VENV.parent)+":/usr/local/bin:/usr/bin:/bin",HOME=str(state),HERMES_HOME=str(state),
                         NO_COLOR="1",LANG="C.UTF-8",PYTHONDONTWRITEBYTECODE="1",HERMES_ENABLE_PROJECT_PLUGINS="0")
                probe=subprocess.run([str(VENV),"-I","-B","-u","-c",MSW_NEXT3_TEST,str(stage/"__init__.py"),name],
                          cwd=state,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=27)
                if probe.returncode!=0 or b"MSW_NEXT3_TEST_OK 10/10" not in probe.stdout:
                    msw_next3_note("HOLD",name,reason="offline_fixture",returncode=probe.returncode);continue
                if cfg.read_bytes()!=prior or metadata.read_bytes()!=metaraw or os.path.lexists(dest) or digest_folder(stage)!=folderhash:
                    msw_next3_note("HOLD",name,reason="concurrent_change");continue
                target=roundtrip_yaml().load(prior.decode("utf-8-sig"));expected=copy.deepcopy(initial)
                for obj in (target,expected):
                    obj["plugins"]["enabled"]=enabled+[name]
                    if obj["plugins"].get("entries") is None:obj["plugins"]["entries"]={}
                    obj["plugins"]["entries"][name]={"granted_capabilities":[],"allow_tool_override":False}
                buf=io.StringIO();roundtrip_yaml().dump(target,buf);after=buf.getvalue().encode()
                if safe_load(after)!=expected:
                    msw_next3_note("HOLD",name,reason="roundtrip");continue
                new_meta=dict(meta);new_meta[name]=localrec
                new_metaraw=json.dumps(new_meta,ensure_ascii=False,sort_keys=True).encode()
                msw_next3_note("TEST_PASS",name,registered=1,fixture="10/10",scanner=PLUGIN_SCANNER_VERSION)
                installed=False
                try:
                    if cfg.read_bytes()!=prior or metadata.read_bytes()!=metaraw or os.path.lexists(dest):raise ValueError("concurrent")
                    os.rename(stage,dest);installed=True
                    atomic(metadata,new_metaraw,metaraw);atomic(cfg,after,prior)
                    actual=read_home_selection(HOME).get("plugins",{})
                    if name not in (actual.get("enabled") or []) or safe_load(cfg.read_bytes())!=expected or json.loads(metadata.read_text())!=new_meta or digest_folder(dest)!=folderhash:
                        raise ValueError("readback")
                    with (state/"receipt.json").open("x") as f:json.dump(dict(name=name,state="configured_enabled",readback="OK",fixture="10/10",registered=1,mode="manual_local_only",revision=rev),f,sort_keys=True)
                    msw_next3_note("PRODUCTION_ENABLED",name,registered=1,readback="OK",mode="manual_local_only")
                except Exception as exc:
                    try:
                        if cfg.read_bytes()==after:atomic(cfg,prior,after)
                        if metadata.read_bytes()==new_metaraw:atomic(metadata,metaraw,new_metaraw)
                        if installed and cfg.read_bytes()==prior and metadata.read_bytes()==metaraw and digest_folder(dest)==folderhash:
                            os.rename(dest,state/"rolled_back")
                        msw_next3_note("ROLLBACK",name,reason=type(exc).__name__)
                    except Exception:msw_next3_note("HOLD",name,reason="rollback_requires_review")
        except Exception as exc:msw_next3_note("HOLD",name,reason=type(exc).__name__)
if __name__=="__main__":
    try:msw_activate_next3()
    except Exception as exc:msw_next3_note("STOP","all",reason=type(exc).__name__)


# Next ten reviewed Atlas candidates: offline manual MSW-compatible tools.
# Existing live plugins, owner disabled settings, pins and scanner remain authoritative.
# Each individual adaptation must pass an isolated Python fixture and config readback.
if __name__ == "__main__" and os.getenv("RENDER_SERVICE_ID")==SERVICE:
    try:
        _script=Path(__file__).with_name("msw_atlas_batch10b.py")
        if _script.is_file() and not _script.is_symlink() and 9000<_script.stat().st_size<80000:
            _run=subprocess.run([sys.executable,"-I","-B","-u",str(_script)],stdin=subprocess.DEVNULL,
                                timeout=225,check=False)
            print("MSWATLAS10B_DRIVER "+json.dumps({"exit":_run.returncode}),flush=True)
        else:
            print("MSWATLAS10B_DRIVER HOLD script_missing_or_changed",flush=True)
    except Exception as _batch_error:
        print("MSWATLAS10B_DRIVER HOLD "+type(_batch_error).__name__,flush=True)


# Heartbeat2: source-preserving offline recurrence preview, not a scheduler.
HB_STATE=BASE/"msw-atlas-heartbeat-preview-20261214-r1"
HB_REV="68d82548b915f8f09fdbc19da3f4d270f6891c7e"
HB_PINS={"plugin.yaml":"266438088339ebe7b23a1214d9680a589768d8ed","__init__.py":"bc8a19eda5e074b7b35aa632dbe9cd34fb17b563","heartbeat2/schedule.py":"dd78a1201ed12f095bac592163e24a10df84c7d5","LICENSE":"57bc88a15a0ee8266c259b2667e64608d3f7e292"}
HB_CODE=r'''"""MSW explicit scheduling preview using pinned Heartbeat2 algorithms.
No scheduler, watchers, model wakes, messages, file writes or network.
"""
import json
from .schedule_local import parse_duration,next_every,quiet_end
NAME='msw_heartbeat_preview'
SCHEMA={'name':NAME,'description':'Preview one recurrence and quiet-hour boundary from an explicit timestamp. Does not create, modify or execute any schedule.','parameters':{'type':'object','properties':{'now_epoch':{'type':'integer'},'interval':{'type':'string','maxLength':64},'timezone':{'type':'string','enum':['UTC','Europe/Warsaw']},'quiet_hours':{'type':'string','maxLength':11}},'required':['now_epoch','interval','timezone','quiet_hours'],'additionalProperties':False}}
def run(args,**_):
    if type(args) is not dict or set(args)!={'now_epoch','interval','timezone','quiet_hours'}:
        return json.dumps({'ok':False,'error':'input'})
    n,i,t,q=(args[k] for k in ('now_epoch','interval','timezone','quiet_hours'))
    if type(n) is not int or not 1577836800<=n<=4102444800 or type(i) is not str or not 1<=len(i)<=64 or type(t) is not str or t not in ('UTC','Europe/Warsaw') or type(q) is not str or len(q)>11:
        return json.dumps({'ok':False,'error':'bounds'})
    try:
        seconds=parse_duration(i)
        if not 60<=seconds<=2678400:return json.dumps({'ok':False,'error':'interval_bounds'})
        due=next_every(n,seconds)
        quiet=quiet_end(n,q,t)
        return json.dumps({'ok':True,'interval_seconds':seconds,'next_due_epoch':due,'quiet_until_epoch':quiet,'timezone':t,'preview_only':True,'schedule_created':False,'model_calls':0,'external_calls':0},sort_keys=True)
    except (ValueError,TypeError,OverflowError,KeyError,OSError):
        return json.dumps({'ok':False,'error':'invalid_schedule'})
def register(ctx):
    ctx.register_tool(name=NAME,toolset='msw_local_planning',schema=SCHEMA,handler=run)
'''
HB_FIXTURE=r'''import importlib.util,sys,json,os,re,math,datetime,typing
from pathlib import Path
from zoneinfo import ZoneInfo
zones=[ZoneInfo('UTC'),ZoneInfo('Europe/Warsaw')]
src=Path(sys.argv[1]).resolve()
def deny(event,args):
    if event.startswith(('socket.','subprocess.','sqlite3.')) or event in ('os.system','os.fork','os.exec','os.posix_spawn','os.rename','os.remove','os.mkdir'):
        raise PermissionError('offline_fixture')
    if event=='open':
        if len(args)>2 and isinstance(args[2],int) and args[2]&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND):
            raise PermissionError('write_fixture')
        if isinstance(args[0],str) and args[0].startswith('/var/data/msw-hermes/home/'):
            raise PermissionError('production_home')
sys.addaudithook(deny)
spec=importlib.util.spec_from_file_location('msw_heartbeat_fixture',src/'__init__.py',submodule_search_locations=[str(src)])
m=importlib.util.module_from_spec(spec);sys.modules[spec.name]=m;spec.loader.exec_module(m)
class C:
    def register_tool(self,**kwargs):self.tool=kwargs
c=C();m.register(c);f=c.tool['handler']
assert c.tool['name']=='msw_heartbeat_preview'
def call(x):return json.loads(f(x))
def at(s):return int(datetime.datetime.fromisoformat(s).timestamp())
base={'now_epoch':at('2026-12-14T22:30:00+01:00'),'interval':'1h30m','timezone':'Europe/Warsaw','quiet_hours':'22:00-08:00'}
r=call(base);assert r['ok'] and r['interval_seconds']==5400 and r['next_due_epoch']==base['now_epoch']+5400
assert r['quiet_until_epoch']==at('2026-12-15T08:00:00+01:00')
assert r['preview_only'] and not r['schedule_created'] and r['model_calls']==0 and r['external_calls']==0
assert call(dict(base,quiet_hours=''))['quiet_until_epoch'] is None
assert call(dict(base,timezone='UTC'))['ok']
assert not call(dict(base,interval='0s'))['ok']
assert not call(dict(base,interval='100w'))['ok']
assert not call(dict(base,timezone='../../etc/passwd'))['ok']
assert not call(dict(base,quiet_hours='invalid'))['ok']
assert not call(dict(base,now_epoch=True))['ok']
print('MSWHEARTBEAT_FIXTURE_OK 10/10')
'''
def hb_note(event,**details):
    print("MSWHEARTBEAT",event,json.dumps(details,sort_keys=True,separators=(",",":"))[:900],flush=True)

def activate_heartbeat_preview():
    if os.getenv("RENDER_SERVICE_ID")!=SERVICE:return
    os.umask(0o077)
    if not pdir(HOME) or not pdir(BASE) or not VENV.is_file():return hb_note("HOLD",reason="paths")
    HB_STATE.mkdir(mode=0o700,exist_ok=True)
    if not pdir(HB_STATE) or HB_STATE.stat().st_uid!=os.geteuid() or HB_STATE.stat().st_mode&0o077:return hb_note("HOLD",reason="state_path")
    with os.fdopen(os.open(HB_STATE/"lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600),"w") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if (HB_STATE/"receipt.json").exists():
            record=json.loads(safe_bytes(HB_STATE/"receipt.json"))
            from hermes_yaml import safe_load
            current=safe_load(safe_bytes(HOME/"config.yaml"))
            if record.get("state")=="configured_enabled" and "heartbeat2" in (current.get("plugins",{}).get("enabled") or []) and pdir(HOME/"plugins"/"heartbeat2") and digest_folder(HOME/"plugins"/"heartbeat2")==record.get("tree_sha256"):return hb_note("DONE",reason="existing_verified_receipt")
            return hb_note("HOLD",reason="receipt_drift")
        _activate_heartbeat_preview_locked()

def _activate_heartbeat_preview_locked():
    import copy
    from hermes_yaml import safe_load,roundtrip_yaml
    from tools.plugin_guard import scan_plugin,PLUGIN_SCANNER_VERSION
    from pm.plugins_state import read_home_selection
    name="heartbeat2";tool="msw_heartbeat_preview"
    plugins=HOME/"plugins";config=HOME/"config.yaml";metadata=plugins/".install-metadata.json";dest=plugins/name
    if not pdir(plugins) or config.resolve()!=config or metadata.resolve()!=metadata:return hb_note("HOLD",reason="profile_paths")
    original=safe_bytes(config);metaraw=safe_bytes(metadata)
    initial=safe_load(original);plugs=initial["plugins"];meta=json.loads(metaraw.decode("utf-8-sig"))
    if re.search(rb"(?im)^\s*scan_on_install:\s*(false|no|off|0)\b",original):return hb_note("HOLD",reason="scanner_disabled")
    enabled=list(plugs.get("enabled") or []);entries=plugs.get("entries") or {}
    if name in enabled or name in entries or name in meta or name in (plugs.get("disabled") or []) or name in (plugs.get("disabled_by_update") or []) or os.path.lexists(dest):return hb_note("HOLD",reason="existing_or_owner_setting")
    for other in plugins.iterdir():
        if not pdir(other):continue
        for mp in (other/"plugin.yaml",other/"plugin.json"):
            if not mp.is_file():continue
            manifest=safe_load(safe_bytes(mp))
            if isinstance(manifest,dict) and (manifest.get("name")==name or tool in (manifest.get("provides_tools") or [])):return hb_note("HOLD",reason="manifest_collision")
    src=ATLAS/"profiles"/"atlas"/"plugins"/name
    if not pdir(src):return hb_note("HOLD",reason="source_missing")
    receipts=[json.loads(line) for line in safe_bytes(ATLAS/"receipts.jsonl").decode().splitlines() if line.strip()]
    if not any(x.get("plugin")==name and x.get("status")=="VERIFIED" and x.get("revision")==HB_REV for x in receipts):return hb_note("HOLD",reason="receipt_mismatch")
    rec=json.loads(safe_bytes(src.parent/".install-metadata.json").decode("utf-8-sig")).get(name,{})
    if rec.get("revision")!=HB_REV or rec.get("pinned") is not True or rec.get("allow_removed"):return hb_note("HOLD",reason="source_pin_mismatch")
    inputs={}
    for filename,pin in HB_PINS.items():
        p=src/filename
        if p.resolve()!=p:return hb_note("HOLD",reason="source_path",file=filename)
        data=safe_bytes(p)
        if inbox_blob(data)!=pin:return hb_note("HOLD",reason="blob_mismatch",file=filename)
        inputs[filename]=data
    upstream_verdict=scan_plugin(src).verdict
    if upstream_verdict!="safe":return hb_note("HOLD",reason="upstream_scanner_"+upstream_verdict)
    upstream=safe_load(inputs["plugin.yaml"])
    if upstream.get("name")!=name or str(upstream.get("version"))!="0.5.10" or upstream.get("requires_hermes")!=">=0.21.6" or upstream.get("license")!="Apache-2.0":return hb_note("HOLD",reason="manifest")
    manifest={"name":name,"label":"MSW Heartbeat2 - offline schedule preview","version":"0.5.10+msw.1","description":"Preview recurrence and quiet hours from explicit input; no scheduler, watchers, hooks, model calls or network.","author":upstream.get("author"),"license":"Apache-2.0","kind":"standalone","manifest_version":1,"requires_hermes":upstream.get("requires_hermes"),"provides_tools":[tool],"provides_hooks":[],"capabilities":[]}
    work=Path(tempfile.mkdtemp(prefix="batch-",dir=HB_STATE));stage=work/name;stage.mkdir(mode=0o700)
    (stage/"plugin.yaml").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n")
    (stage/"__init__.py").write_text(HB_CODE)
    # Retain exactly the reviewed pure scheduling functions from the pinned source.
    import ast
    source=inputs["heartbeat2/schedule.py"].decode("utf-8")
    tree=ast.parse(source)
    wanted=("parse_duration","zone","_hm","_local_instant","next_every","quiet_end")
    defs={n.name:n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in wanted}
    const=[n for n in tree.body if isinstance(n,ast.Assign) and len(n.targets)==1 and isinstance(n.targets[0],ast.Name) and n.targets[0].id=="_DURATION"]
    if set(defs)!=set(wanted) or len(const)!=1 or any(n.decorator_list for n in defs.values()):return hb_note("HOLD",reason="pure_functions")
    selected="\n\n".join(ast.get_source_segment(source,n) for n in [const[0]]+[defs[k] for k in wanted])
    (stage/"schedule_local.py").write_text('"""MSW extraction of pinned Apache-2.0 Heartbeat2 scheduling functions; all watcher and model code omitted."""\nfrom datetime import datetime, timedelta, tzinfo\nimport math, re\nfrom zoneinfo import ZoneInfo\n\n'+selected+"\n")
    (stage/"LICENSE").write_bytes(inputs["LICENSE"])
    (stage/"MSW_MODIFICATIONS.md").write_text("Limited offline preview of Heartbeat2 0.5.10, copyright Electric Sheep. Retains six pinned original scheduling functions and the fixed duration regex; replaces root and manifest. Removes the scheduler, hooks, watchers, provider calls, messages and automatic tasks. Upstream Apache-2.0 license retained. Revision: "+HB_REV+"\n")
    for p in stage.glob("*.py"):compile(p.read_bytes(),p.name,"exec")
    verdict=scan_plugin(stage)
    if verdict.verdict!="safe":return hb_note("HOLD",reason="local_scanner_"+verdict.verdict)
    stagehash=digest_folder(stage);localrec=dict(rec)
    localrec.update(msw_local_variant="heartbeat2-schedule-preview-v1",msw_upstream_revision=HB_REV,msw_tree_sha256=stagehash)
    oldstate=STATE
    try:
        globals()["STATE"]=HB_STATE
        loaded,why,count=test(name,stage,localrec)
    finally:globals()["STATE"]=oldstate
    if not loaded or count!=1:return hb_note("HOLD",reason="isolated_registration",registered=count,detail=str(why)[:120])
    env=dict(PATH=str(VENV.parent)+":/usr/local/bin:/usr/bin:/bin",HOME=str(work),HERMES_HOME=str(work),PYTHONDONTWRITEBYTECODE="1",HERMES_ENABLE_PROJECT_PLUGINS="0",NO_COLOR="1",LANG="C.UTF-8")
    probe=subprocess.run([str(VENV),"-I","-B","-u","-c",HB_FIXTURE,str(stage)],cwd=work,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=27)
    if probe.returncode!=0 or b"MSWHEARTBEAT_FIXTURE_OK 10/10" not in probe.stdout:
        diag=probe.stdout.decode("utf-8","replace")[-5000:]
        kinds=re.findall(r"(?m)^(AssertionError|PermissionError|ImportError|ModuleNotFoundError|RuntimeError|AttributeError|ValueError|TypeError|FileNotFoundError|ZoneInfoNotFoundError|SyntaxError|KeyError|IndexError|OSError)(?::|$)",diag)
        return hb_note("HOLD",reason="offline_fixture",returncode=probe.returncode,error_type=kinds[-1] if kinds else "unknown")
    if digest_folder(stage)!=stagehash or config.read_bytes()!=original or metadata.read_bytes()!=metaraw or os.path.lexists(dest):return hb_note("HOLD",reason="concurrent_change")
    target=roundtrip_yaml().load(original.decode("utf-8-sig"));expected=copy.deepcopy(initial)
    for obj in (target,expected):
        obj["plugins"]["enabled"]=enabled+[name]
        if obj["plugins"].get("entries") is None:obj["plugins"]["entries"]={}
        obj["plugins"]["entries"][name]={"granted_capabilities":[],"allow_tool_override":False}
    buf=io.StringIO();roundtrip_yaml().dump(target,buf);new=buf.getvalue().encode()
    if safe_load(new)!=expected:return hb_note("HOLD",reason="config_roundtrip")
    new_meta=dict(meta);new_meta[name]=localrec;new_meta_bytes=json.dumps(new_meta,ensure_ascii=False,sort_keys=True).encode()
    (work/"config.before").write_bytes(original);(work/"metadata.before").write_bytes(metaraw)
    hb_note("TEST_PASS",source_files=len(inputs),registered=count,fixture="schedule_preview_10_of_10",scanner=PLUGIN_SCANNER_VERSION)
    installed=False
    try:
        if config.read_bytes()!=original or metadata.read_bytes()!=metaraw or os.path.lexists(dest):raise ValueError("concurrent_change")
        os.rename(stage,dest);installed=True
        atomic(metadata,new_meta_bytes,metaraw);atomic(config,new,original)
        selection=read_home_selection(HOME).get("plugins",{})
        if name not in (selection.get("enabled") or []) or safe_load(config.read_bytes())!=expected or json.loads(metadata.read_text())!=new_meta or digest_folder(dest)!=stagehash:raise ValueError("readback")
        receipt={"name":name,"version":"0.5.10+msw.1","state":"configured_enabled","upstream_revision":HB_REV,"tree_sha256":stagehash,"registered":count,"fixture":"schedule_preview_10_of_10","readback":"OK"}
        with (HB_STATE/"receipt.json").open("x") as f:json.dump(receipt,f,sort_keys=True)
    except Exception as exc:
        try:
            if config.read_bytes()==new:atomic(config,original,new)
            if config.read_bytes()==original and metadata.read_bytes()==new_meta_bytes:atomic(metadata,metaraw,new_meta_bytes)
            if installed and config.read_bytes()==original and metadata.read_bytes()==metaraw and digest_folder(dest)==stagehash:os.rename(dest,work/"rolled_back_heartbeat_preview")
            hb_note("ROLLBACK",reason=type(exc).__name__,config_restored=config.read_bytes()==original,metadata_restored=metadata.read_bytes()==metaraw)
        except Exception as e:hb_note("HOLD",reason="rollback_requires_review",detail=type(e).__name__)
        return
    hb_note("PRODUCTION_ENABLED",name=name,version="0.5.10+msw.1",registered=count,readback="OK",mode="manual_schedule_preview_only",other_settings_preserved=True)

if __name__=="__main__":
    try:activate_heartbeat_preview()
    except Exception as exc:hb_note("STOP",reason=type(exc).__name__)



# Read-only prerequisites for still-staged plugins. No key access or provider calls.
if __name__=="__main__" and os.getenv("RENDER_SERVICE_ID")==SERVICE:
    try:
        from importlib.metadata import version,PackageNotFoundError
        deps={}
        for package in ("tenuo","path-jail","opentelemetry-api","opentelemetry-sdk","opentelemetry-exporter-otlp-proto-http","opentelemetry-exporter-otlp-proto-grpc","langfuse","requests","icalendar","jsonschema","PyYAML","python-dateutil"):
            try:deps[package]=version(package)
            except PackageNotFoundError:deps[package]=None
        binaries={n:bool(shutil.which(n)) for n in ("blender","snyk","bwrap","node","npx")}
        print("MSWNEXT15_PREREQUISITES",json.dumps(dict(dependencies=deps,binaries=binaries),sort_keys=True),flush=True)
    except Exception as exc:print("MSWNEXT15_PREREQUISITES HOLD",type(exc).__name__,flush=True)


# MSW Atlas: reverse-order twenty previously verified but still isolated plugins.
# Intentionally enable *restricted manual local adapters*, not external upstream
# provider/channel/telephony/payment capabilities. Each candidate is separately
# scanned, offline-tested and atomically read back with an on-disk receipt.
if __name__=="__main__" and os.getenv("RENDER_SERVICE_ID")==SERVICE:
    try:
        _reverse_script=Path(__file__).with_name("msw_atlas_reverse20_20261214.py")
        if _reverse_script.is_file() and not _reverse_script.is_symlink() and 14000 < _reverse_script.stat().st_size < 65000:
            _result=subprocess.run([sys.executable,"-I","-B","-u",str(_reverse_script)],
                stdin=subprocess.DEVNULL,timeout=490,check=False)
            print("MSWATLAS20_DRIVER "+json.dumps({"exit":_result.returncode}),flush=True)
        else:
            print("MSWATLAS20_DRIVER HOLD source_guard",flush=True)
    except Exception as _exc:
        print("MSWATLAS20_DRIVER HOLD "+type(_exc).__name__,flush=True)


# Final ten previously staged Atlas entries, starting from the end of the
# staging list. The original plugins remain in their isolated profiles.
# Only non-network MSW-authored compatibility preview tools may be enabled;
# protected owner selections, source revisions, scanner and real readback gate
# every operation. No outbound calls, paid endpoints or external control.
if __name__=="__main__" and os.getenv("RENDER_SERVICE_ID")==SERVICE:
    try:
        _last10=Path(__file__).with_name("msw_atlas_final10_20261214.py")
        if _last10.is_file() and not _last10.is_symlink() and 12000 < _last10.stat().st_size < 50000:
            _last10_run=subprocess.run([sys.executable,"-I","-B","-u",str(_last10)],
                stdin=subprocess.DEVNULL,timeout=320,check=False)
            print("MSWATLASFINAL10_DRIVER "+json.dumps({"exit":_last10_run.returncode}),flush=True)
        else:
            print("MSWATLASFINAL10_DRIVER HOLD source_guard",flush=True)
    except Exception as _last10_err:
        print("MSWATLASFINAL10_DRIVER HOLD "+type(_last10_err).__name__,flush=True)


# Palisade: upgrade from a local preview to the actual documented public DNS
# MCP read endpoint only. No account, writes, credentials or model sampling.
if __name__=="__main__" and os.getenv("RENDER_SERVICE_ID")==SERVICE:
    try:
        _public=Path(__file__).with_name("msw_palisade_public_activate.py")
        if _public.is_file() and not _public.is_symlink() and inbox_blob(safe_bytes(_public,limit=40000))=="2113e058c5c59cc4c4def9c8dae264f40fc75dc5":
            _public_run=subprocess.run([sys.executable,"-I","-B","-u",str(_public)],stdin=subprocess.DEVNULL,timeout=60,check=False)
            print("MSWPALISADE_DRIVER",json.dumps({"exit":_public_run.returncode}),flush=True)
        else:
            print("MSWPALISADE_DRIVER HOLD source_guard",flush=True)
    except Exception as _public_error:
        print("MSWPALISADE_DRIVER HOLD",type(_public_error).__name__,flush=True)


# Independent MSW-owned safe manual CUA preview. This is NOT a native
# installation or execution of the scanner-cautioned cua-spaces upstream tree.
if __name__=="__main__" and os.getenv("RENDER_SERVICE_ID")==SERVICE:
    try:
        _cua_script=Path(__file__).with_name("msw_cua_safe_preview_activate.py")
        if _cua_script.is_file() and not _cua_script.is_symlink() and 8000<_cua_script.stat().st_size<25000:
            _cua_run=subprocess.run([sys.executable,"-I","-B","-u",str(_cua_script)],
                stdin=subprocess.DEVNULL,timeout=140,check=False)
            print("MSWCUASAFE_DRIVER "+json.dumps({"exit":_cua_run.returncode}),flush=True)
        else:
            print("MSWCUASAFE_DRIVER HOLD source_guard",flush=True)
    except Exception as _cua_err:
        print("MSWCUASAFE_DRIVER HOLD "+type(_cua_err).__name__,flush=True)


# MSW bundled discovery and native security-guidance admission. No new packages.
BUNDLE_STATE=BASE/"msw-native-bundled-audit-20261214-r1"
BUNDLE_PINS={"plugin.yaml":"0224a28029806e272d26670eeb7acf5bd56b7010","__init__.py":"e3c5645248695c5ed17aafee90ad4fa02df242ee","patterns.py":"b1403264b5e5b8365c7b08103e9eb6c52ac34bfe","LICENSE":"d645695673349e3947e8e5ae42332d0ac3164cd7","README.md":"ca5a8e367180c9f34841909fe662ededb827da94","NOTICE":"cb5067c3d085089aec61cdc06d8f29c274df410f"}
BUNDLE_FIXTURE=r'''import importlib.util,json,logging,os,re,sys,typing
from pathlib import Path
src=Path(sys.argv[1]).resolve()
allowed={str(src/n) for n in ('__init__.py','patterns.py','plugin.yaml','LICENSE')}
def audit(event,args):
    if event.startswith(('socket.','subprocess.','sqlite3.')) or event in ('os.system','os.fork','os.exec','os.posix_spawn','os.rename','os.remove','os.mkdir'):
        raise PermissionError('offline_fixture')
    if event=='open':
        if len(args)>2 and isinstance(args[2],int) and args[2]&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND):
            raise PermissionError('write_fixture')
        if isinstance(args[0],str):
            p=str(Path(args[0]).resolve())
            if p.startswith('/var/data/msw-hermes/home/') and p not in allowed:
                raise PermissionError('production_home')
sys.addaudithook(audit)
spec=importlib.util.spec_from_file_location('msw_native_security_fixture',src/'__init__.py',submodule_search_locations=[str(src)])
m=importlib.util.module_from_spec(spec);sys.modules[spec.name]=m;spec.loader.exec_module(m)
class C:
    def __init__(self):self.hooks={}
    def register_hook(self,n,f):
        assert n not in self.hooks
        self.hooks[n]=f
ctx=C();m.register(ctx)
assert set(ctx.hooks)=={'pre_tool_call','transform_tool_result'}
assert len(m._COMPILED)==25
f=ctx.hooks['transform_tool_result'];pre=ctx.hooks['pre_tool_call']
safe={'path':'synthetic.py','content':'print("MSW test")'}
unsafe={'path':'synthetic.py','content':'yaml.load(untrusted)'}
assert f(tool_name='write_file',args=safe,result='ok') is None
out=f(tool_name='write_file',args=unsafe,result='ok')
assert out.startswith('ok') and 'unsafe_yaml_load' in out
assert pre(tool_name='write_file',args=unsafe) is None
assert f(tool_name='read_file',args=unsafe,result='ok') is None
assert f(tool_name='write_file',args=unsafe,result='{"error":"synthetic"}') is None
assert f(tool_name='write_file',args=unsafe,result={'ok':True}) is None
assert f(tool_name='patch',args={'path':'synthetic.py','new_string':'verify=False'},result='ok') is not None
assert f(tool_name='skill_manage',args={'file_path':'fixture.py','file_content':'pickle.load(x)'},result='ok') is not None
print('MSWBUNDLED_FIXTURE_OK 10/10')
'''

def bundled_note(event,**details):
    print("MSWBUNDLED20261214",event,json.dumps(details,sort_keys=True,ensure_ascii=True,separators=(",",":"))[:6500],flush=True)

def msw_audit_and_admit_bundled():
    if os.getenv("RENDER_SERVICE_ID")!=SERVICE:return
    import copy
    from hermes_yaml import safe_load,roundtrip_yaml
    from hermes_cli.plugins import get_bundled_plugins_dir,VALID_HOOKS
    from hermes_cli.plugins_discovery import collect_directory_manifests,resolve_manifest_winners,gate_manifest
    from hermes_cli.plugins_loader import _plugin_home_scope
    from tools.plugin_guard import scan_plugin,PLUGIN_SCANNER_VERSION
    from pm.plugins_state import read_home_selection
    os.umask(0o077)
    if not pdir(HOME) or not pdir(BASE) or not VENV.is_file():return bundled_note("HOLD",reason="runtime_paths")
    cfg=HOME/"config.yaml"
    if cfg.resolve()!=cfg:return bundled_note("HOLD",reason="profile_config_path")
    BUNDLE_STATE.mkdir(mode=0o700,exist_ok=True)
    if not pdir(BUNDLE_STATE) or BUNDLE_STATE.stat().st_uid!=os.geteuid() or BUNDLE_STATE.stat().st_mode&0o077:return bundled_note("HOLD",reason="state_permissions")
    with os.fdopen(os.open(BUNDLE_STATE/"lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600),"w") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        original=safe_bytes(cfg);initial=safe_load(original)
        if not isinstance(initial,dict) or not isinstance(initial.get("plugins"),dict):return bundled_note("HOLD",reason="config_shape")
        ps=initial["plugins"];enabled=ps.get("enabled");disabled=ps.get("disabled") or []
        if not isinstance(enabled,list) or any(type(x) is not str for x in enabled) or not isinstance(disabled,list) or any(type(x) is not str for x in disabled):return bundled_note("HOLD",reason="selection_shape")
        quarantined=ps.get("disabled_by_update") or []
        if not isinstance(quarantined,list) or any(type(x) is not str for x in quarantined):return bundled_note("HOLD",reason="quarantine_shape")
        with _plugin_home_scope(HOME):
            winners=resolve_manifest_winners(collect_directory_manifests())
        rows=[];missing=[];disabled_names=[]
        for key,m in sorted(winners.items()):
            if not isinstance(key,str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./-]{0,127}",key):continue
            if m.source=="bundled":
                gate=gate_manifest(m,set(disabled)|set(quarantined),set(enabled))
                rows.append(dict(name=key,kind=m.kind,selected=key in enabled or m.name in enabled,action=gate.action))
            elif m.source=="user":
                if key in disabled or m.name in disabled or key in quarantined or m.name in quarantined:disabled_names.append(key)
                elif key not in enabled and m.name not in enabled:missing.append(key)
        bundled_note("INVENTORY",bundled=rows,user_manifests=sum(m.source=="user" for m in winners.values()),user_not_selected=missing,user_disabled=disabled_names,explicit_selections=len(set(enabled)))
        name="security-guidance";m=winners.get(name)
        if m is None or m.source!="bundled" or not m.path:return bundled_note("HOLD",name=name,reason="missing_or_shadowed")
        if name in disabled or name in quarantined:return bundled_note("HOLD",name=name,reason="owner_or_quarantine")
        if re.search(rb"(?im)^\s*scan_on_install:\s*(false|no|off|0)\b",original):return bundled_note("HOLD",name=name,reason="scanner_off")
        if any(os.getenv(k,"").lower() in {"1","true","yes","on"} for k in ("SECURITY_GUIDANCE_BLOCK","SECURITY_GUIDANCE_DISABLE")):
            return bundled_note("HOLD",name=name,reason="existing_security_mode")
        if not {"msw-control","msw-server-agents"}.issubset(set(enabled)):return bundled_note("HOLD",name=name,reason="core_controls")
        if name not in enabled and name in (ps.get("entries") or {}):return bundled_note("HOLD",name=name,reason="existing_operator_settings")
        src=Path(m.path)
        if not pdir(src) or src!=get_bundled_plugins_dir().resolve()/name:return bundled_note("HOLD",name=name,reason="source_path")
        if m.version!="0.1.0" or m.kind!="standalone" or m.requires_env or m.python_dependencies or m.capabilities or m.provides_tools or set(m.provides_hooks)!={"pre_tool_call","transform_tool_result"}:
            return bundled_note("HOLD",name=name,reason="manifest_drift")
        if not set(m.provides_hooks).issubset(VALID_HOOKS):return bundled_note("HOLD",name=name,reason="runtime_hooks")
        for filename,pin in BUNDLE_PINS.items():
            f=src/filename
            if f.resolve()!=f or inbox_blob(safe_bytes(f))!=pin:return bundled_note("HOLD",name=name,reason="source_pin",file=filename)
        report=scan_plugin(src)
        # Owner authorized individual caution review on 2026-12-14. This is
        # only for this exact, fully pinned built-in pattern library. Never
        # relax the scanner or admit a critical finding / executable match.
        reviewed_caution=False
        if report.verdict!="safe":
            import tokenize
            from tools.skills_guard import _COMPILED_THREAT_PATTERNS
            findings=[dict(file=f.file,line=f.line,id=f.pattern_id,severity=f.severity) for f in report.findings]
            bundled_note("SCAN_FINDINGS",name=name,verdict=report.verdict,findings=findings[:45])
            if report.verdict!="caution" or any(f.severity=="critical" for f in report.findings):
                return bundled_note("HOLD",name=name,reason="source_scanner",verdict=report.verdict)
            # Refuse any additional source, executable, asset or committed
            # bytecode. The six exact files, including README and NOTICE, were reviewed independently.
            actual_files=set()
            for item in src.rglob("*"):
                if item.is_symlink():return bundled_note("HOLD",name=name,reason="source_symlink")
                if item.is_file():actual_files.add(item.relative_to(src).as_posix())
            if actual_files!=set(BUNDLE_PINS):
                return bundled_note("HOLD",name=name,reason="unreviewed_extra_files",extra_count=len(actual_files-set(BUNDLE_PINS)))
            source=safe_bytes(src/"patterns.py").decode("utf-8-sig")
            lines=source.splitlines()
            tokens=list(tokenize.generate_tokens(io.StringIO(source).readline))
            rules={}
            for rx,pid,_,_,_ in _COMPILED_THREAT_PATTERNS:
                rules.setdefault(pid,[]).append(rx)
            highs=[f for f in report.findings if f.severity=="high"]
            def purely_literal(f):
                # The only eligible high findings are lexical matches inside
                # string literals in the independently reviewed pattern table.
                # Not even comments in other modules qualify. Invisible
                # Unicode, structural/binary and unknown rules always HOLD.
                if f.file!="patterns.py" or not 1<=f.line<=len(lines) or f.pattern_id not in rules:return False
                line=lines[f.line-1]
                matches=[x for rx in rules[f.pattern_id] for x in rx.finditer(line)]
                if not matches:return False
                return all(any(t.type==tokenize.STRING and t.start[0]<=f.line<=t.end[0]
                    and (t.start[0]<f.line or t.start[1]<=x.start())
                    and (t.end[0]>f.line or x.end()<=t.end[1]) for t in tokens) for x in matches)
            if not highs or not all(purely_literal(f) for f in highs):
                return bundled_note("HOLD",name=name,reason="unresolved_scanner_findings",reviewed_literal_count=sum(purely_literal(f) for f in highs),high_count=len(highs))
            # The scanner itself remains unchanged. This is a per-version
            # manual CAUTION review of false positives, not a global override.
            reviewed_caution=True
            bundled_note("CAUTION_REVIEWED_LITERAL_ONLY",name=name,high_count=len(highs),scanner=PLUGIN_SCANNER_VERSION,source_files=len(actual_files),original_verdict=report.verdict)
        source_hash=digest_folder(src)
        receipt=BUNDLE_STATE/"receipt.json"
        if receipt.exists():
            r=json.loads(safe_bytes(receipt))
            if name in enabled and r.get("tree_sha256")==source_hash:return bundled_note("DONE",name=name,reason="existing_verified_receipt")
            return bundled_note("HOLD",name=name,reason="receipt_drift")
        work=Path(tempfile.mkdtemp(prefix="probe-",dir=BUNDLE_STATE))
        env=dict(PATH=str(VENV.parent)+":/usr/local/bin:/usr/bin:/bin",HOME=str(work),HERMES_HOME=str(work),LANG="C.UTF-8",NO_COLOR="1",PYTHONDONTWRITEBYTECODE="1",PYTHONNOUSERSITE="1",HERMES_ENABLE_PROJECT_PLUGINS="0")
        p=subprocess.run([str(VENV),"-I","-B","-u","-c",BUNDLE_FIXTURE,str(src)],env=env,cwd=work,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=27)
        if p.returncode!=0 or b"MSWBUNDLED_FIXTURE_OK 10/10" not in p.stdout:
            diag=p.stdout.decode("utf-8","replace")[-5000:]
            kinds=re.findall(r"(?m)^(AssertionError|PermissionError|ImportError|ModuleNotFoundError|RuntimeError|AttributeError|ValueError|TypeError|FileNotFoundError|SyntaxError|KeyError|IndexError|OSError)(?::|$)",diag)
            return bundled_note("HOLD",name=name,reason="offline_fixture",returncode=p.returncode,error_type=kinds[-1] if kinds else "unknown")
        bundled_note("TEST_PASS",name=name,source="bundled",version=m.version,fixture="10/10",hooks=2,rules=25,scanner=PLUGIN_SCANNER_VERSION)
        if cfg.read_bytes()!=original or digest_folder(src)!=source_hash:return bundled_note("HOLD",name=name,reason="concurrent_change")
        if name in enabled:return bundled_note("ALREADY_CONFIGURED",name=name,source="bundled",readback="OK",hooks=2)
        target=roundtrip_yaml().load(original.decode("utf-8-sig"));expected=copy.deepcopy(initial)
        for obj in (target,expected):
            obj["plugins"]["enabled"]=enabled+[name]
        buf=io.StringIO();roundtrip_yaml().dump(target,buf);after=buf.getvalue().encode()
        if safe_load(after)!=expected:return bundled_note("HOLD",name=name,reason="roundtrip")
        (work/"config.before").write_bytes(original)
        try:
            if digest_folder(src)!=source_hash:raise ValueError("source_drift")
            atomic(cfg,after,original)
            actual=read_home_selection(HOME)
            if actual!=expected or gate_manifest(m,set(disabled)|set(quarantined),set(actual["plugins"]["enabled"])).action!="load":raise ValueError("readback")
            with receipt.open("x") as f:json.dump(dict(name=name,version=m.version,state="configured_enabled",readback="OK",tree_sha256=source_hash,source="bundled",fixture="10/10",scanner_verdict=report.verdict,reviewed_caution=reviewed_caution),f,sort_keys=True)
        except Exception as exc:
            if cfg.read_bytes()==after:atomic(cfg,original,after)
            return bundled_note("ROLLBACK",name=name,reason=type(exc).__name__)
        bundled_note("PRODUCTION_ENABLED",name=name,version=m.version,source="bundled",readback="OK",mode="warnings_only",hooks=2,rules=25,scanner_verdict=report.verdict,reviewed_caution=reviewed_caution,other_settings_preserved=True)

if __name__=="__main__":
    try:msw_audit_and_admit_bundled()
    except Exception as exc:bundled_note("STOP",reason=type(exc).__name__)


# Final audit after all configured legacy/native activation stages: strictly
# read-only against active home. No plugin imports, network, provider calls,
# auto-installs, CUA Space creation, payment or state-changing probes.
if __name__=="__main__" and os.getenv("RENDER_SERVICE_ID")==SERVICE:
    try:
        _audit=Path(__file__).with_name("hermes_atlas_postflight.py")
        if _audit.is_file() and not _audit.is_symlink() and 8000<_audit.stat().st_size<25000:
            _probe=subprocess.run([sys.executable,"-I","-B","-u",str(_audit)],
                stdin=subprocess.DEVNULL,timeout=95,check=False)
            print("MSWATLASPOST_DRIVER "+json.dumps({"exit":_probe.returncode}),flush=True)
        else:
            print("MSWATLASPOST_DRIVER HOLD source_guard",flush=True)
    except Exception as _post_exc:
        print("MSWATLASPOST_DRIVER HOLD "+type(_post_exc).__name__,flush=True)


# Read-only audit of previously caution-held Atlas sources. Do not fetch,
# import, run or enable these sources. No credentials, models or network.
def msw_audit_held_caution():
    if os.getenv("RENDER_SERVICE_ID")!=SERVICE:return
    from tools.plugin_guard import scan_plugin,PLUGIN_SCANNER_VERSION
    names={"ai-usage-monitor":"60627f37fbfcd576ed930b9853372dfe3f269f43",
           "codex-chat-look":"fec73c8a8c837ee905a0f1fdebbaae7d680002ef",
           "lithermes":"3a0d3ee1cd521f5c37e5be2da97fde21f2667d1e",
           "mock-review":"e66a19990d2799e90c8a3e80c77d3dc25b300bc2"}
    def emit(event,**data):
        print("MSWCAUTIONREVIEW",event,json.dumps(data,ensure_ascii=True,sort_keys=True)[:5500],flush=True)
    av=shutil.which("clamscan")
    emit("SCANNER",hermes=PLUGIN_SCANNER_VERSION,clamav_available=bool(av),scope="local_staged_sources_only")
    if not pdir(ATLAS):return emit("HOLD",reason="atlas_path")
    receipts={x["plugin"]:x for x in (json.loads(l) for l in safe_bytes(ATLAS/"receipts.jsonl").decode().splitlines() if l.strip()) if isinstance(x.get("plugin"),str)}
    profiles=ATLAS/"profiles"
    if not pdir(profiles):return emit("HOLD",reason="profiles_path")
    for name,pin in names.items():
        try:
            row=receipts.get(name,{})
            if row.get("status")!="CAUTION" or row.get("revision")!=pin:
                emit("HOLD",name=name,reason="receipt_or_pin",status=row.get("status"));continue
            sources=[p/"plugins"/name for p in profiles.iterdir() if pdir(p) and pdir(p/"plugins") and pdir(p/"plugins"/name)]
            if len(sources)!=1:
                emit("HOLD",name=name,reason="staged_source_not_available" if not sources else "ambiguous_sources");continue
            source=sources[0]
            meta=json.loads(safe_bytes(source.parent/".install-metadata.json").decode("utf-8-sig")).get(name,{})
            if meta.get("revision")!=pin or meta.get("pinned") is not True or meta.get("allow_removed"):
                emit("HOLD",name=name,reason="local_integrity_unproven");continue
            scan=scan_plugin(source)
            findings=[dict(file=x.file,line=x.line,id=x.pattern_id,severity=x.severity) for x in scan.findings]
            emit("STATIC_SCAN",name=name,verdict=scan.verdict,findings=findings[:40],count=len(findings))
            if av:
                # The existing antivirus, if installed, gets only this pinned
                # candidate's source directory and no environment secrets.
                env={"PATH":"/usr/bin:/bin","LANG":"C.UTF-8"}
                try:
                    p=subprocess.run([av,"--recursive","--infected","--no-summary","--max-filesize=10M","--max-scansize=20M",str(source)],env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=45)
                    emit("ANTIVIRUS",name=name,exit=p.returncode,result={0:"no_detection",1:"detection"}.get(p.returncode,"scan_error"))
                except (OSError,subprocess.TimeoutExpired):emit("ANTIVIRUS",name=name,result="unavailable_or_timeout")
            emit("HOLD",name=name,reason="full_manual_review_required")
        except Exception as exc:emit("HOLD",name=name,reason=type(exc).__name__)
if __name__=="__main__":
    try:msw_audit_held_caution()
    except Exception as exc:print("MSWCAUTIONREVIEW STOP",type(exc).__name__,flush=True)


# Restore held Atlas sources ONLY into a separate private, non-executable review
# directory; no imports, installs or enablement. Exact source+manifest pins.
if __name__=="__main__" and os.getenv("RENDER_SERVICE_ID")==SERVICE:
    try:
        _held=Path(__file__).with_name("msw_atlas_held_source_audit.py")
        if _held.is_file() and not _held.is_symlink() and inbox_blob(safe_bytes(_held,limit=20000))=="22851c828418438073d4b5e4f52bc74d0ece0f54":
            _held_env=dict(PATH=str(VENV.parent)+":/usr/local/bin:/usr/bin:/bin",HOME=str(BASE),LANG="C.UTF-8",PYTHONNOUSERSITE="1",PYTHONDONTWRITEBYTECODE="1",HERMES_ENABLE_PROJECT_PLUGINS="0",RENDER_SERVICE_ID=SERVICE)
            _held_run=subprocess.run([sys.executable,"-I","-B","-u",str(_held)],env=_held_env,stdin=subprocess.DEVNULL,timeout=300,check=False)
            print("MSWATLASHELDREVIEW_DRIVER",json.dumps({"exit":_held_run.returncode}),flush=True)
        else:
            print("MSWATLASHELDREVIEW_DRIVER HOLD source_guard",flush=True)
    except Exception as _held_exc:
        print("MSWATLASHELDREVIEW_DRIVER HOLD",type(_held_exc).__name__,flush=True)


# Admit reviewed local-only upstream AI Usage Monitor dashboard after source review.
if __name__=="__main__" and os.getenv("RENDER_SERVICE_ID")==SERVICE:
    try:
        _aum=Path(__file__).with_name("msw_ai_usage_dashboard_activate.py")
        if _aum.is_file() and not _aum.is_symlink() and inbox_blob(safe_bytes(_aum,limit=30000))=="9618b3e38b0706582fe3a3b2965e438def65bde6":
            _aum_run=subprocess.run([sys.executable,"-I","-B","-u",str(_aum)],stdin=subprocess.DEVNULL,timeout=140,check=False)
            print("MSWAUM_DRIVER",json.dumps({"exit":_aum_run.returncode}),flush=True)
        else:
            print("MSWAUM_DRIVER HOLD source_guard",flush=True)
    except Exception as _aum_exc:
        print("MSWAUM_DRIVER HOLD",type(_aum_exc).__name__,flush=True)


# Stage the official 0.23.4 candidate on the existing disk, separately from
# the running 0.23.0. No production config/DB mutation or runtime cutover.
if __name__=="__main__" and os.getenv("RENDER_SERVICE_ID")==SERVICE:
    try:
        _upgrade=Path(__file__).with_name("msw_hermes_0234_upgrade_stage.py")
        if _upgrade.is_file() and not _upgrade.is_symlink() and inbox_blob(safe_bytes(_upgrade,limit=35000))=="88ac6b67cf49413851eddb811c7071edd7ebbd6b":
            _upgrade_env=dict(PATH=str(VENV.parent)+":/usr/local/bin:/usr/bin:/bin",HOME=str(BASE),LANG="C.UTF-8",PYTHONNOUSERSITE="1",PYTHONDONTWRITEBYTECODE="1",HERMES_ENABLE_PROJECT_PLUGINS="0",RENDER_SERVICE_ID=SERVICE)
            _upgrade_run=subprocess.run([sys.executable,"-I","-B","-u",str(_upgrade)],env=_upgrade_env,stdin=subprocess.DEVNULL,timeout=700,check=False)
            print("MSWHERMES0234_DRIVER",json.dumps({"exit":_upgrade_run.returncode}),flush=True)
        else:
            print("MSWHERMES0234_DRIVER HOLD source_guard",flush=True)
    except Exception as _upgrade_exc:
        print("MSWHERMES0234_DRIVER HOLD",type(_upgrade_exc).__name__,flush=True)


# Stage existing native-session adapters for the verified Hermes candidate.
# No modification to the active supervisor, config, provider, DB or queue.
if __name__=="__main__" and os.getenv("RENDER_SERVICE_ID")==SERVICE:
    try:
        _adapter_stage=Path(__file__).with_name("msw_hermes_0234_adapter_stage.py")
        if _adapter_stage.is_file() and not _adapter_stage.is_symlink() and inbox_blob(safe_bytes(_adapter_stage,limit=35000))=="fb800c9d8bd8dcd7c38ca70a87c9acd96df93ed5":
            _adapter_env=dict(PATH=str(VENV.parent)+":/usr/local/bin:/usr/bin:/bin",HOME=str(BASE),LANG="C.UTF-8",PYTHONNOUSERSITE="1",PYTHONDONTWRITEBYTECODE="1",HERMES_ENABLE_PROJECT_PLUGINS="0",RENDER_SERVICE_ID=SERVICE)
            _adapter_run=subprocess.run([sys.executable,"-I","-B","-u",str(_adapter_stage)],env=_adapter_env,stdin=subprocess.DEVNULL,timeout=400,check=False)
            print("MSWHERMES0234ADAPTER_DRIVER",json.dumps({"exit":_adapter_run.returncode}),flush=True)
        else:
            print("MSWHERMES0234ADAPTER_DRIVER HOLD source_guard",flush=True)
    except Exception as _adapter_exc:
        print("MSWHERMES0234ADAPTER_DRIVER HOLD",type(_adapter_exc).__name__,flush=True)



# The pinned supervisor starts a private runtime. Use its existing native
# bootstrap for the operator skill and readback. Never launch another worker.
if __name__ == "__main__" and os.getenv("RENDER_SERVICE_ID") == SERVICE:
    try:
        _op_file = Path(__file__).with_name("hermes_operator_native.py")
        if os.getenv("MSW_HERMES_POLICY_ENABLED") != "1":
            print("MSW_OPERATOR HOLD policy_disabled", flush=True)
        elif _op_file.is_symlink() or inbox_blob(safe_bytes(_op_file, limit=32000)) != "681b02ab01e13e89939cad745f75961adb716bd4":
            print("MSW_OPERATOR HOLD source_guard", flush=True)
        else:
            _op_env = dict(PATH=str(VENV.parent) + ":/usr/local/bin:/usr/bin:/bin",
                           HOME=str(BASE), LANG="C.UTF-8", PYTHONDONTWRITEBYTECODE="1",
                           RENDER_SERVICE_ID=SERVICE, HERMES_ENABLE_PROJECT_PLUGINS="0",
                           MSW_HERMES_POLICY_ENABLED=os.environ["MSW_HERMES_POLICY_ENABLED"],
                           MSW_RUNTIME_MODE="render-free")
            _op_result = subprocess.run([sys.executable, "-I", "-B", "-u", str(_op_file), "--install"],
                                        stdin=subprocess.DEVNULL, env=_op_env, timeout=165, check=False)
            print("MSW_OPERATOR driver_exit", _op_result.returncode, flush=True)
    except Exception as _op_exc:
        print("MSW_OPERATOR HOLD", type(_op_exc).__name__, flush=True)

# Read-only cutover preflight: migration and old-reader test on private copy.
if __name__=="__main__" and os.getenv("RENDER_SERVICE_ID")==SERVICE:
    try:
        _cutover=Path(__file__).with_name("msw_hermes_0234_cutover_preflight.py")
        if _cutover.is_file() and not _cutover.is_symlink() and inbox_blob(safe_bytes(_cutover,limit=35000))=="b7ad5f8abf29af72440321c888321e360d1cc8e9":
            _cutover_env=dict(PATH=str(VENV.parent)+":/usr/local/bin:/usr/bin:/bin",HOME=str(BASE),LANG="C.UTF-8",PYTHONNOUSERSITE="1",PYTHONDONTWRITEBYTECODE="1",HERMES_ENABLE_PROJECT_PLUGINS="0",RENDER_SERVICE_ID=SERVICE)
            _cutover_run=subprocess.run([sys.executable,"-I","-B","-u",str(_cutover)],env=_cutover_env,stdin=subprocess.DEVNULL,timeout=260,check=False)
            print("MSWHERMES0234CUTOVER_DRIVER",json.dumps({"exit":_cutover_run.returncode}),flush=True)
        else:
            print("MSWHERMES0234CUTOVER_DRIVER HOLD source_guard",flush=True)
    except Exception as _cutover_exc:
        print("MSWHERMES0234CUTOVER_DRIVER HOLD",type(_cutover_exc).__name__,flush=True)


# Static staging of version-blocked Atlas source trees against the pinned
# official 0.23.4 plugin API. No upstream code execution or engine switch.
if __name__=="__main__" and os.getenv("RENDER_SERVICE_ID")==SERVICE:
    try:
        _version_preflight=Path(__file__).with_name("msw_atlas_version_preflight.py")
        if _version_preflight.is_file() and not _version_preflight.is_symlink() and inbox_blob(safe_bytes(_version_preflight,limit=30000))=="38aa6a11a3521871e47e729c7737610e316ab948":
            _version_env=dict(PATH=str(VENV.parent)+":/usr/local/bin:/usr/bin:/bin",HOME=str(BASE),LANG="C.UTF-8",PYTHONNOUSERSITE="1",PYTHONDONTWRITEBYTECODE="1",HERMES_ENABLE_PROJECT_PLUGINS="0",RENDER_SERVICE_ID=SERVICE)
            _version_run=subprocess.run([sys.executable,"-I","-B","-u",str(_version_preflight)],env=_version_env,stdin=subprocess.DEVNULL,timeout=240,check=False)
            print("MSWATLASVERSION_DRIVER",json.dumps({"exit":_version_run.returncode}),flush=True)
        else:
            print("MSWATLASVERSION_DRIVER HOLD source_guard",flush=True)
    except Exception as _version_exc:
        print("MSWATLASVERSION_DRIVER HOLD",type(_version_exc).__name__,flush=True)

# Isolated profile for the three source-verified candidates. No production enablement.
if __name__=="__main__" and os.getenv("RENDER_SERVICE_ID")==SERVICE:
    try:
        _offline=Path(__file__).with_name("msw_atlas_offline.py")
        _offline_py=BASE/"upgrade-0.23.4-8fc037444731-r1/env/bin/python"
        if inbox_blob(safe_bytes(_offline,limit=15000))!="fd3754a01ca18a8bbabb6cfa2c800377f063546c":
            raise ValueError("unverified_installer")
        _offline_run=subprocess.run([str(_offline_py),"-I","-B","-u",str(_offline)],
            env=dict(PATH="/usr/bin:/bin",LANG="C.UTF-8",PYTHONNOUSERSITE="1",HERMES_ENABLE_PROJECT_PLUGINS="0"),
            stdin=subprocess.DEVNULL,timeout=260,check=False)
        print("MSWATLASOFFLINE EXIT",_offline_run.returncode,flush=True)
    except Exception as _offline_error:
        print("MSWATLASOFFLINE HOLD",type(_offline_error).__name__,flush=True)

# Run the pinned local release inspector only after verified offline provisioning.
if __name__=="__main__" and os.getenv("RENDER_SERVICE_ID")==SERVICE:
    try:
        _worker_file=Path(__file__).with_name("msw_atlas_worker.py")
        if _offline_run.returncode or inbox_blob(safe_bytes(_worker_file,limit=20000))!="38c2d0b77f2febcf04a48847926905326c40d076":
            raise ValueError("unverified_worker")
        _inspection=subprocess.run([str(_offline_py),"-I","-B","-u",str(_worker_file)],
            env=dict(PATH="/usr/bin:/bin",LANG="C.UTF-8",PYTHONNOUSERSITE="1",HERMES_ENABLE_PROJECT_PLUGINS="0"),
            stdin=subprocess.DEVNULL,timeout=140,check=False)
        print("MSWATLASWORKER EXIT",_inspection.returncode,flush=True)
    except Exception as _inspection_error:
        print("MSWATLASWORKER HOLD",type(_inspection_error).__name__,flush=True)
