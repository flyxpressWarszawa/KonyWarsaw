"""Admit reviewed AI Usage Monitor runtime, aggregate current-profile dashboard only.

Uses upstream SQL aggregation and UI chart (Apache-2.0); excludes development,
installer and desktop code, disables remote quota calls and session row output.
No additional listener or change to Hermes's dashboard authentication.
"""
import copy, fcntl, hashlib, importlib.util, io, json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path
BASE=Path("/var/data/msw-hermes")
HOME=BASE/"home"
ATLAS=BASE/"atlas-20261214-a2"
SOURCE=BASE/"atlas-held-review-20261214-r1/ai-usage-monitor"
STATE=BASE/"atlas-ai-usage-dashboard-20261214-r1"
VENV=BASE/"envs/v0.23.0-2bd378ed1b8d/bin/python"
SERVICE="srv-dbltdb9srm7s73ec0v00"
NAME="ai-usage-monitor"
REV="60627f37fbfcd576ed930b9853372dfe3f269f43"
PINS={
"plugin.yaml":"c2d9ca3b53d53440a1c9d003f78977de04c59474",
"__init__.py":"5b0babdb4bb0c1777a0872dafdb136c4ef8d963a",
"dashboard/manifest.json":"a4715182977cab26ed9e2d834a78f79d86dd04ba",
"dashboard/plugin_api.py":"05e1894f30cc1f208687b09ec4622c1ae50578dd",
"dashboard/dist/index.js":"4327054be8ae9c8d665acaa2695c4007824d40e5",
"dashboard/dist/style.css":"76370275cb49b5eccf76fa7db1f0819b153ed025",
"LICENSE":"472d6f0fa067dbe80f198560a8b11f2b3a81abb4",
"NOTICE":"f40ed2c586dcaf9de5df88c2a43588897c8efe43",
}
ROUTES=r'''def _require_usage_operator(request: Request) -> None:
    from hermes_cli.plugin_host_http_auth import admitted_for_sensitive_route
    if not admitted_for_sensitive_route(request):
        raise HTTPException(status_code=401, detail="Unauthorized")

@router.get("/health", dependencies=[Depends(_require_usage_operator)])
def health() -> dict[str, Any]:
    return {"ok": True, "plugin": "ai-usage-monitor", "mode":"msw_current_profile_aggregate"}

@router.get("/snapshot", dependencies=[Depends(_require_usage_operator)])
def snapshot(provider: str = Query(default="auto", max_length=64)) -> dict[str, Any]:
    return {"ok":True,"account":{"available":False,"provider":"local",
            "reason":"MSW local-only mode: no provider quota requests.","windows":[],"details":[]}}

@router.get("/history", dependencies=[Depends(_require_usage_operator)])
def history(
    days: int = Query(default=7, ge=1, le=90),
    limit: int = Query(default=30, ge=1, le=200),
    bucket_start: int | None = Query(default=None, ge=0),
    scope: str = Query(default="current", pattern="^current$"),
) -> dict[str, Any]:
    if scope != "current":
        raise HTTPException(status_code=422, detail="current profile only")
    try:
        payload = _current_profile_history(days, 0, bucket_start)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="invalid history bucket") from exc
    payload["rows"]=[]
    payload["profiles"]=[]
    payload["rows_truncated"]=False
    payload["row_count"]=0
    return {"ok":True,"history":payload}
'''
FIXTURE=r'''import asyncio,hashlib,importlib.util,json,os,sqlite3,sys,time,types
from pathlib import Path
from urllib.parse import urlsplit
from fastapi import FastAPI
import hermes_constants
import anyio._backends._asyncio
import sysconfig
root=Path(sys.argv[1]);api=Path(sys.argv[2])
prod=Path("/var/data/msw-hermes/home")
runtime_dirs=[]
for key in ("stdlib","platstdlib","purelib","platlib"):
    candidate=sysconfig.get_path(key)
    if not candidate:continue
    candidate=Path(candidate).resolve()
    if not candidate.is_relative_to(prod/"tools"):continue
    rel=candidate.relative_to(prod/"tools").parts
    if len(rel)>=2 and (rel[0]=="python" or rel[0].startswith("python-3.14.9")):
        runtime_dirs.append(candidate)
phase="fixture_setup"
def summarize(exc):
    pending=[exc];rows=[]
    while pending and len(rows)<8:
        x=pending.pop(0)
        children=getattr(x,"exceptions",None)
        if isinstance(children,(tuple,list)) and children:
            pending.extend(children);continue
        row={"type":type(x).__name__}
        if isinstance(x,PermissionError) and str(x) in ("production_home","offline_fixture"):row["gate"]=str(x)
        if isinstance(x,NameError):
            value=getattr(x,"name",None)
            if isinstance(value,str) and value.isidentifier() and len(value)<=60:row["name"]=value
        loc=[];tb=x.__traceback__
        while tb:
            filename=tb.tb_frame.f_code.co_filename
            if filename=="<string>" or filename==str(api):
                loc.append({"source":"fixture" if filename=="<string>" else "dashboard","line":tb.tb_lineno,"function":tb.tb_frame.f_code.co_name[:60]})
            tb=tb.tb_next
        row["locations"]=loc[-6:];rows.append(row)
    return rows
def check(value,label):
    if not value:raise AssertionError(label)
def guard(event,args):
    if event in ("socket.connect","socket.sendto","socket.getaddrinfo","subprocess.Popen","os.system","os.fork","os.exec","os.posix_spawn"):
        raise PermissionError("offline_fixture")
    if event=="open" and args and isinstance(args[0],str) and args[0].startswith(str(prod)+"/"):
        path=Path(args[0]);mode=args[1] if len(args)>1 else None
        flags=args[2] if len(args)>2 and isinstance(args[2],int) else 0
        readonly=mode in (None,"r","rb") and not flags&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND)
        resolved=path.resolve();rel=path.relative_to(prod).parts
        if (readonly and path.suffix in (".py",".pyc",".so",".pth",".pyi")
            and not set(rel)&{".ssh",".aws","vault","secrets",".."}
            and any(path.is_relative_to(rt) and resolved.is_relative_to(rt) for rt in runtime_dirs)):
            return
        raise PermissionError("production_home")
async def request(app,url,authorized=False):
    # Direct ASGI protocol, no HTTP client, TCP server, lifespan task group or
    # credentials. The trusted IPC decision is supplied only by the fixture.
    target=urlsplit(url)
    scope={"type":"http","asgi":{"version":"3.0","spec_version":"2.4"},
        "http_version":"1.1","method":"GET","scheme":"http","path":target.path,
        "raw_path":target.path.encode(),"query_string":target.query.encode(),
        "root_path":"","headers":[(b"host",b"fixture.invalid")],
        "client":("127.0.0.1",1),"server":("fixture.invalid",80),
        "state":{"fixture_authorized":authorized}}
    messages=[];sent=False
    async def receive():
        nonlocal sent
        if not sent:
            sent=True
            return {"type":"http.request","body":b"","more_body":False}
        return {"type":"http.disconnect"}
    async def send(message):
        messages.append(message)
    await app(scope,receive,send)
    starts=[m for m in messages if m["type"]=="http.response.start"]
    check(len(starts)==1,"one_response")
    body=b"".join(m.get("body",b"") for m in messages if m["type"]=="http.response.body")
    return starts[0]["status"],json.loads(body) if body else {},body
async def exercise():
    global phase
    db=root/"state.db"
    now=time.time()
    with sqlite3.connect(db) as con:
        con.execute("CREATE TABLE sessions (id TEXT, source TEXT, model TEXT, billing_provider TEXT, started_at REAL, ended_at REAL, input_tokens INTEGER, output_tokens INTEGER, cache_read_tokens INTEGER, cache_write_tokens INTEGER, reasoning_tokens INTEGER, api_call_count INTEGER, secret_marker TEXT)")
        con.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",("fixture_session_PRIVATE1234567890","telegram","fixture_private_model","fixture_provider",now-60,now-30,120,40,20,10,7,2,"DO_NOT_EXPOSE"))
    before=hashlib.sha256(db.read_bytes()).hexdigest()
    phase="import_dashboard"
    auth=types.ModuleType("hermes_cli.plugin_host_http_auth")
    auth.admitted_for_sensitive_route=lambda req:getattr(req.state,"fixture_authorized",False) is True
    sys.modules["hermes_cli.plugin_host_http_auth"]=auth
    sys.addaudithook(guard)
    spec=importlib.util.spec_from_file_location("msw_aum_fixture",api)
    mod=importlib.util.module_from_spec(spec);sys.modules[spec.name]=mod;spec.loader.exec_module(mod)
    mod.get_hermes_home=lambda:root
    mod.get_default_hermes_root=lambda:root
    app=FastAPI();app.include_router(mod.router)
    phase="unauthorized_routes"
    for route in ("/health","/snapshot","/history"):
        status,_,_=await request(app,route)
        check(status==401,"unauthorized_route")
    phase="authorized_health"
    status,obj,_=await request(app,"/health",True)
    check(status==200 and obj["mode"]=="msw_current_profile_aggregate","health")
    phase="disabled_provider"
    status,obj,_=await request(app,"/snapshot",True)
    check(status==200 and obj["account"]["available"] is False,"no_provider")
    phase="cross_profile_denial"
    status,_,_=await request(app,"/history?scope=all",True)
    check(status==422,"cross_profile_denial")
    phase="history_aggregation"
    status,obj,body=await request(app,"/history?days=7&scope=current",True)
    check(status==200,"history_status")
    h=obj["history"]
    check(h["available"] is True and h["profile_scope"]=="current","history_available")
    check(h["totals"]["input_tokens"]==120 and h["totals"]["output_tokens"]==40,"input_output")
    check(h["totals"]["total_tokens"]==190 and h["totals"]["api_calls"]==2,"total_calls")
    check(h["rows"]==[] and h["profiles"]==[] and h["row_count"]==0,"no_individual_rows")
    check(not any(x in body for x in (b"PRIVATE",b"fixture_private_model",b"DO_NOT_EXPOSE")),"no_private_fields")
    check(h["series"]["points"] and sum(x["total_tokens"] for x in h["series"]["points"])==190,"history_series")
    phase="input_limit"
    status,_,_=await request(app,"/history?days=91",True)
    check(status==422,"input_limit")
    phase="database_unchanged"
    check(hashlib.sha256(db.read_bytes()).hexdigest()==before,"database_unchanged")
try:
    asyncio.run(exercise())
except BaseException as exc:
    print("MSWAUM_FIXTURE_ERROR "+json.dumps([{"phase":phase,"causes":summarize(exc)}],sort_keys=True),flush=True)
    raise SystemExit(1)
print("MSWAUM_FIXTURE_OK 12/12")
'''
def note(event,**detail):
    print("MSWAUM",event,json.dumps(detail,sort_keys=True,ensure_ascii=True)[:1700],flush=True)

def get_legacy():
    p=Path(__file__).with_name("hermes_legacy_activate.py")
    if not p.is_file() or p.is_symlink():raise RuntimeError("legacy_missing")
    spec=importlib.util.spec_from_file_location("msw_aum_helpers",p)
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

def replace_once(s,old,new):
    if s.count(old)!=1:raise ValueError("unexpected_upstream_shape")
    return s.replace(old,new,1)

def cut(s,start,end,replacement=""):
    a=s.index(start);b=s.index(end,a+len(start))
    if b<=a:raise ValueError("unexpected_upstream_shape")
    return s[:a]+replacement+s[b:]

def patch_api(data):
    s=data.decode("utf-8")
    s=replace_once(s,"from agent.account_usage import AccountUsageSnapshot, fetch_account_usage\n","")
    s=replace_once(s,"from hermes_cli.config import load_config\n","")
    s=replace_once(s,"from fastapi import APIRouter, HTTPException, Query","from fastapi import APIRouter, Depends, HTTPException, Query, Request")
    s=cut(s,"SUPPORTED_ACCOUNT_PROVIDERS =","_SAFE_PROVIDER_RE =")
    s=cut(s,"def _configured_provider()","def _readonly_connection(")
    s=cut(s,"def _discover_profile_databases()","def _session_references(")
    # No individual session references belong in aggregate-only mode.
    # Remove *both* reference builders, not just the collision helper.
    s=cut(s,"def _session_references(","def _history_series_shape(")
    # Keep upstream aggregate and time-series SQL; never query individual rows
    # or derive session references. The retained row transformation sees [].
    s=cut(s,"        query = _history_rows_query(columns)","        aggregate = ","        raw_rows = []\n")
    s=cut(s,"        returned_session_ids = ","    except (sqlite3.Error, OSError) as exc:","        global_collisions = {}\n")
    # The original row serializer depends on individual session identifiers.
    # This aggregate-only variant must never query or serialize those rows.
    s=cut(s,"    references = _session_references(","    return {\n        \"available\": True,\n        \"days\": days,","    rows = []\n")
    s=s[:s.index("def _all_profiles_history(")]+ROUTES
    if "fetch_account_usage" in s or "_all_profiles_history" in s or "connection.execute(query" in s:
        raise ValueError("disallowed_runtime_path")
    compile(s,"plugin_api.py","exec")
    return s.encode()

def patch_ui(data):
    s=data.decode("utf-8")
    s=replace_once(s,'const VERSION = "v0.7.5";','const VERSION = "v0.7.5+msw.1";')
    s=replace_once(s,'const scopeState = React.useState("all");','const scopeState = React.useState("current");')
    s=replace_once(s,'              h("option", { value: "current" }, t.currentProfile),\n              h("option", { value: "all" }, t.allProfiles)','              h("option", { value: "current" }, t.currentProfile)')
    s=replace_once(s,'        h(AccountCard, { account: data.account, t: t }),\n','')
    s=replace_once(s,'      !historyUnavailable ? h(ProfileBreakdown, { history: data.history, t: t }) : null,\n','')
    s=replace_once(s,'      !historyUnavailable ? h(HistoryTable, { history: data.history, t: t, selectedBucket: selectedBucket }) : null,\n','')
    s=replace_once(s,'subtitle: "Provider quota, Hermes token counters, and recent history — without reading prompt content."','subtitle: "MSW: current-profile token totals and historical chart. No individual session details."')
    s=replace_once(s,'subtitle: "Quota fournisseur, compteurs de tokens Hermes et historique récent — sans lire le contenu de tes prompts."','subtitle: "MSW : compteurs de tokens du profil actuel et historique agrégé, sans détail des sessions."')
    return s.encode()

def main():
    if os.getenv("RENDER_SERVICE_ID")!=SERVICE:return
    os.umask(0o077)
    legacy=get_legacy()
    from hermes_yaml import safe_load,roundtrip_yaml
    from tools.plugin_guard import scan_plugin,PLUGIN_SCANNER_VERSION
    from pm.plugins_state import read_home_selection
    if not legacy.pdir(BASE) or not legacy.pdir(HOME) or not legacy.pdir(SOURCE) or not VENV.is_file():return note("HOLD",reason="runtime_paths")
    STATE.mkdir(mode=0o700,exist_ok=True)
    if not legacy.pdir(STATE) or STATE.stat().st_uid!=os.geteuid() or STATE.stat().st_mode&0o077:return note("HOLD",reason="state_permissions")
    with os.fdopen(os.open(STATE/"lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600),"w") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        plugins=HOME/"plugins";cfg=HOME/"config.yaml";metadata=plugins/".install-metadata.json";dest=plugins/NAME
        if not legacy.pdir(plugins):return note("HOLD",reason="plugins_path")
        raw=legacy.safe_bytes(cfg);metaraw=legacy.safe_bytes(metadata);initial=safe_load(raw);meta=json.loads(metaraw.decode("utf-8-sig"))
        ps=initial["plugins"];enabled=list(ps.get("enabled") or [])
        if (STATE/"receipt.json").exists():
            rec=json.loads(legacy.safe_bytes(STATE/"receipt.json"))
            if NAME in enabled and legacy.pdir(dest) and legacy.digest_folder(dest)==rec.get("tree_sha256"):return note("DONE",reason="existing_verified_receipt")
            return note("HOLD",reason="receipt_drift")
        if not {"msw-control","msw-server-agents"}.issubset(set(enabled)):return note("HOLD",reason="core_controls")
        if NAME in enabled or NAME in (ps.get("disabled") or []) or NAME in (ps.get("disabled_by_update") or []) or NAME in (ps.get("entries") or {}) or NAME in meta or os.path.lexists(dest):return note("HOLD",reason="existing_or_owner_setting")
        if re.search(rb"(?im)^\s*scan_on_install:\s*(?:false|off|no|0)\b",raw):return note("HOLD",reason="scanner_disabled")
        review=json.loads(legacy.safe_bytes(SOURCE/"review.json"))
        if review.get("name")!=NAME or review.get("revision")!=REV or review.get("files_verified")!=55 or review.get("verdict")!="caution" or review.get("code_executed") is not False:return note("HOLD",reason="source_review")
        findings=review.get("findings",[])
        if len(findings)!=10 or any(f.get("file") in PINS or not isinstance(f.get("file"),str) for f in findings):return note("HOLD",reason="runtime_findings")
        sources={}
        for filename,pin in PINS.items():
            f=SOURCE/"source"/filename
            if f.resolve()!=f:return note("HOLD",reason="source_path",file=filename)
            data=legacy.safe_bytes(f)
            if legacy.inbox_blob(data)!=pin:return note("HOLD",reason="source_pin",file=filename)
            sources[filename]=data
        # Original manifest + upstream dashboard, only runtime files and license.
        manifest=safe_load(sources["plugin.yaml"])
        if manifest.get("name")!=NAME or str(manifest.get("version"))!="0.7.5":return note("HOLD",reason="manifest_drift")
        manifest.update(version="0.7.5+msw.1",description="AI Usage Monitor: local current-profile aggregate token history dashboard; no provider quota or session details.")
        dash=json.loads(sources["dashboard/manifest.json"])
        if dash.get("api")!="plugin_api.py" or dash.get("entry")!="dist/index.js":return note("HOLD",reason="dashboard_manifest")
        dash.update(version="0.7.5+msw.1",description="MSW current-profile token totals and history, no external quota requests.")
        work=Path(tempfile.mkdtemp(prefix="batch-",dir=STATE));stage=work/NAME;stage.mkdir(mode=0o700)
        for filename,data in sources.items():
            p=stage/filename;p.parent.mkdir(parents=True,exist_ok=True)
            if filename=="plugin.yaml":data=(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n").encode()
            elif filename=="dashboard/manifest.json":data=(json.dumps(dash,ensure_ascii=False,indent=2)+"\n").encode()
            elif filename=="dashboard/plugin_api.py":data=patch_api(data)
            elif filename=="dashboard/dist/index.js":data=patch_ui(data)
            p.write_bytes(data)
        (stage/"MSW_MODIFICATIONS.md").write_text("Apache-2.0 runtime adaptation of BlueTeamForge AI Usage Monitor at "+REV+". Upstream aggregate SQL and dashboard chart retained. Excludes desktop and installation/test scripts; no provider requests, detailed rows, cross-profile scope or new HTTP listener.\n")
        verdict=scan_plugin(stage)
        if verdict.verdict!="safe":return note("HOLD",reason="runtime_scanner",verdict=verdict.verdict,findings=[dict(file=f.file,id=f.pattern_id,severity=f.severity) for f in verdict.findings][:12])
        stagehash=legacy.digest_folder(stage)
        node=shutil.which("node")
        if not node:return note("HOLD",reason="node_missing")
        js=subprocess.run([node,"--check",str(stage/"dashboard/dist/index.js")],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=12,env={"PATH":"/usr/bin:/bin","LANG":"C.UTF-8"})
        if js.returncode:return note("HOLD",reason="javascript_syntax")
        localrec=dict(pinned=True,revision=REV,allow_removed=False,source="github",msw_upstream_revision=REV,msw_local_variant="upstream-dashboard-local-aggregate-v1",msw_tree_sha256=stagehash)
        old=legacy.STATE
        try:
            legacy.STATE=STATE
            loaded,why,count=legacy.test(NAME,stage,localrec)
        finally:legacy.STATE=old
        if not loaded:return note("HOLD",reason="native_discovery",registered=count,detail=str(why)[:120])
        fixture=work/"fixture";fixture.mkdir(mode=0o700)
        env=dict(PATH=str(VENV.parent)+":/usr/local/bin:/usr/bin:/bin",HOME=str(fixture),HERMES_HOME=str(fixture),NO_COLOR="1",LANG="C.UTF-8",PYTHONDONTWRITEBYTECODE="1",PYTHONNOUSERSITE="1",HERMES_ENABLE_PROJECT_PLUGINS="0")
        p=subprocess.run([str(VENV),"-I","-B","-u","-c",FIXTURE,str(fixture),str(stage/"dashboard/plugin_api.py")],env=env,cwd=fixture,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=35)
        if p.returncode!=0 or b"MSWAUM_FIXTURE_OK 12/12" not in p.stdout:
            diag=p.stdout.decode("utf-8","replace")[-16000:]
            errors=re.findall(r"(?m)^(AssertionError|PermissionError|ImportError|ModuleNotFoundError|RuntimeError|AttributeError|ValueError|TypeError|FileNotFoundError|SyntaxError|KeyError|IndexError|OSError|ExceptionGroup)(?::|$)",diag)
            lines=re.findall(r'(?m)^\s*File "<string>", line (\d{1,5})(?:,|$)',diag)
            traces=re.findall(r"(?m)^MSWAUM_FIXTURE_ERROR (\[[^\r\n]+\])$",diag)
            safe_trace=[]
            if traces:
                try:
                    parsed=json.loads(traces[-1])
                    if isinstance(parsed,list):safe_trace=parsed[:8]
                except (ValueError,TypeError):pass
            return note("HOLD",reason="isolated_dashboard_fixture",returncode=p.returncode,error_type=errors[-1] if errors else "unknown",fixture_line=int(lines[-1]) if lines else 0,route_diagnostic=safe_trace)
        if legacy.digest_folder(stage)!=stagehash or cfg.read_bytes()!=raw or metadata.read_bytes()!=metaraw or os.path.lexists(dest):return note("HOLD",reason="concurrent_change")
        target=roundtrip_yaml().load(raw.decode("utf-8-sig"));expected=copy.deepcopy(initial)
        for obj in (target,expected):
            obj["plugins"]["enabled"]=enabled+[NAME]
            if obj["plugins"].get("entries") is None:obj["plugins"]["entries"]={}
            obj["plugins"]["entries"][NAME]={"granted_capabilities":[],"allow_tool_override":False}
        buf=io.StringIO();roundtrip_yaml().dump(target,buf);after=buf.getvalue().encode()
        if safe_load(after)!=expected:return note("HOLD",reason="config_roundtrip")
        newmeta=dict(meta);newmeta[NAME]=localrec;newbytes=json.dumps(newmeta,ensure_ascii=False,sort_keys=True).encode()
        (work/"config.before").write_bytes(raw);(work/"metadata.before").write_bytes(metaraw)
        note("TEST_PASS",source_files=len(sources),fixture="12/12",scanner=PLUGIN_SCANNER_VERSION,native_registration=count,js_syntax="OK",upstream_runtime=True)
        installed=False
        try:
            if cfg.read_bytes()!=raw or metadata.read_bytes()!=metaraw or os.path.lexists(dest):raise ValueError("concurrent")
            os.rename(stage,dest);installed=True
            legacy.atomic(metadata,newbytes,metaraw);legacy.atomic(cfg,after,raw)
            selection=read_home_selection(HOME).get("plugins",{})
            if NAME not in (selection.get("enabled") or []) or safe_load(cfg.read_bytes())!=expected or json.loads(metadata.read_text())!=newmeta or legacy.digest_folder(dest)!=stagehash:raise ValueError("readback")
            with (STATE/"receipt.json").open("x") as f:json.dump(dict(name=NAME,version="0.7.5+msw.1",state="configured_enabled",source_revision=REV,tree_sha256=stagehash,readback="OK",fixture="12/12",dashboard_live_access_verified=False),f,sort_keys=True)
        except Exception as exc:
            try:
                if cfg.read_bytes()==after:legacy.atomic(cfg,raw,after)
                if metadata.read_bytes()==newbytes:legacy.atomic(metadata,metaraw,newbytes)
                if installed and cfg.read_bytes()==raw and metadata.read_bytes()==metaraw and legacy.digest_folder(dest)==stagehash:os.rename(dest,work/"rolled_back")
                return note("ROLLBACK",reason=type(exc).__name__)
            except Exception:return note("HOLD",reason="rollback_requires_review")
        note("PRODUCTION_ENABLED",name=NAME,version="0.7.5+msw.1",mode="upstream_dashboard_aggregate_current_profile",readback="OK",fixture="12/12",other_settings_preserved=True,dashboard_live_access_verified=False)
if __name__=="__main__":
    try:main()
    except Exception as exc:note("HOLD",reason=type(exc).__name__)
