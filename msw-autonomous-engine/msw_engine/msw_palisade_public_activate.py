"""MSW: actual, read-only public Palisade MCP connection.
No credentials, account changes, paid tools, or customer data. Test example.com.
Admission only after a real MCP handshake, exact tool inventory and public DNS audit.
"""
import asyncio, copy, fcntl, hashlib, importlib.util, io, json, os, re, subprocess, sys, tempfile
from pathlib import Path
BASE=Path("/var/data/msw-hermes")
HOME=BASE/"home"
ATLAS=BASE/"atlas-20261214-a2"
VENV=BASE/"envs/v0.23.0-2bd378ed1b8d/bin/python"
STATE=BASE/"msw-atlas-palisade-public-20261214-r3"
PREVIOUS_STATES=(BASE/"msw-atlas-palisade-public-20261214-r1",BASE/"msw-atlas-palisade-public-20261214-r2")
SERVICE="srv-dbltdb9srm7s73ec0v00"
REV="6a9a9e78dd1458d6b8b9cd341b62d36a7403bdb5"
URL="https://api.palisade.email/mcp/public"
NAME="palisade-public"
PROBE=r'''import asyncio, json, inspect
from tools import mcp_tool as core
from tools.mcp_tool_common import mcp_field
phase="sdk"
responses=[]
async def record_response(response):
    if len(responses)<16:
        responses.append({"status":int(response.status_code),"method":str(response.request.method)[:8]})
def failures(exc):
    pending=[exc]; rows=[]
    while pending and len(rows)<8:
        x=pending.pop(0)
        children=getattr(x,"exceptions",None)
        if isinstance(children,(tuple,list)) and children:
            pending.extend(children); continue
        row={"type":type(x).__name__}
        status=getattr(getattr(x,"response",None),"status_code",None)
        if type(status) is int and 100<=status<=599:row["http_status"]=status
        code=getattr(getattr(x,"error",None),"code",None)
        if type(code) is int:row["rpc_code"]=code
        # Classify certificate and DNS failure without exposing exception text,
        # addresses, response payloads, headers or credentials.
        message=str(x).lower()
        if "certificate verify failed" in message:row["category"]="certificate_verification"
        elif "name or service not known" in message or "temporary failure in name resolution" in message:row["category"]="dns_resolution"
        elif "connection refused" in message:row["category"]="connection_refused"
        elif "unexpected content type" in message:row["category"]="content_type"
        rows.append(row)
    return rows
async def run():
    global phase
    if not core._ensure_mcp_sdk() or not core._MCP_NEW_HTTP:
        return {"ok":False,"reason":"mcp_http_sdk_unavailable"}
    httpx=core.sdk_httpx()
    if httpx is None:
        return {"ok":False,"reason":"http_client_unavailable"}
    phase="http_client"
    async with httpx.AsyncClient(trust_env=False,follow_redirects=False,timeout=httpx.Timeout(15.0),
          headers={"Accept":"application/json, text/event-stream"},event_hooks={"response":[record_response]}) as client:
        opts={"http_client":client}
        if "max_sse_event_size" in inspect.signature(core.streamable_http_client).parameters:
            opts["max_sse_event_size"]=1048576
        phase="transport"
        async with core.streamable_http_client("https://api.palisade.email/mcp/public",**opts) as streams:
            async with core.ClientSession(streams[0],streams[1]) as session:
                phase="initialize"
                await session.initialize()
                phase="list_tools"
                page=await session.list_tools()
                tools={t.name:t for t in page.tools}
                if mcp_field(page,"next_cursor","nextCursor") or set(tools)!={"audit_domain","validate_spf_include"}:
                    return {"ok":False,"reason":"unexpected_tool_inventory","count":len(tools)}
                schema=mcp_field(tools["audit_domain"],"input_schema","inputSchema")
                if not isinstance(schema,dict) or "domain" not in schema.get("properties",{}) or not set(schema.get("required",[])) <= {"domain"}:
                    return {"ok":False,"reason":"unexpected_audit_schema"}
                phase="public_audit"
                result=await session.call_tool("audit_domain",arguments={"domain":"example.com"})
                if mcp_field(result,"is_error","isError",True) is not False:
                    return {"ok":False,"reason":"audit_tool_error"}
                content=mcp_field(result,"structured_content","structuredContent")
                chunks=[getattr(x,"text","") for x in getattr(result,"content",[]) if getattr(x,"type","")=="text"]
                if not content and not any(chunks):
                    return {"ok":False,"reason":"empty_audit"}
                if isinstance(content,dict) and (content.get("error") or content.get("ok") is False):
                    return {"ok":False,"reason":"audit_application_error"}
                for chunk in chunks:
                    try:
                        obj=json.loads(chunk)
                        if isinstance(obj,dict) and (obj.get("error") or obj.get("ok") is False):
                            return {"ok":False,"reason":"audit_application_error"}
                    except (ValueError,TypeError):
                        pass
                combined=json.dumps(content,ensure_ascii=True,default=str)+" ".join(chunks)
                if "example.com" not in combined.lower():
                    return {"ok":False,"reason":"audit_domain_not_confirmed"}
                phase="verified_audit"
                return {"ok":True,"tools":sorted(tools),"audit_domain":"example.com","audit_response":True}
try:
    result=asyncio.run(asyncio.wait_for(run(),timeout=35))
except Exception as exc:
    result={"ok":False,"reason":type(exc).__name__,"causes":failures(exc)}
result["phase"]=phase
result["http_responses"]=responses
print("MSWPALISADE_PROBE "+json.dumps(result,sort_keys=True),flush=True)
'''

def note(event,**detail):
    print("MSWPALISADE "+event+" "+json.dumps(detail,sort_keys=True,ensure_ascii=True)[:900],flush=True)

def get_legacy():
    path=Path(__file__).with_name("hermes_legacy_activate.py")
    if not path.is_file() or path.is_symlink():raise RuntimeError("legacy_missing")
    spec=importlib.util.spec_from_file_location("msw_palisade_helpers",path)
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

def main():
    if os.getenv("RENDER_SERVICE_ID")!=SERVICE:return
    os.umask(0o077)
    legacy=get_legacy()
    from hermes_yaml import safe_load,roundtrip_yaml
    from tools.plugin_guard import scan_plugin
    if not legacy.pdir(BASE) or not legacy.pdir(HOME) or not VENV.is_file():return note("HOLD",reason="runtime")
    STATE.mkdir(mode=0o700,exist_ok=True)
    if not legacy.pdir(STATE) or STATE.stat().st_uid!=os.geteuid() or STATE.stat().st_mode&0o077:return note("HOLD",reason="state_path")
    with os.fdopen(os.open(STATE/"lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600),"w") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        cfg=HOME/"config.yaml"
        if cfg.resolve()!=cfg:return note("HOLD",reason="config_path")
        initial=legacy.safe_bytes(cfg);original=safe_load(initial)
        if not isinstance(original,dict):return note("HOLD",reason="config")
        servers=original.get("mcp_servers") or {}
        if not isinstance(servers,dict):return note("HOLD",reason="server_config")
        # Only the documented unauthenticated public-DNS methods are exposed.
        # Explicitly disable model sampling, user input requests, prompts,
        # resources and events so this endpoint cannot expand its own scope.
        wanted={"url":URL,"trust":"untrusted","strict_redirect_headers":True,
                "timeout":30,"connect_timeout":15,
                "tools":{"include":["audit_domain","validate_spf_include"],"prompts":False,"resources":False},
                "sampling":{"enabled":False},"elicitation":{"enabled":False},"events":False,
                "supports_parallel_tool_calls":False}
        if (STATE/"receipt.json").exists():
            if servers.get(NAME)==wanted:return note("DONE",reason="verified_receipt")
            return note("HOLD",reason="config_drift")
        if any((state/"receipt.json").exists() for state in PREVIOUS_STATES):return note("HOLD",reason="previous_success_receipt_requires_review")
        if NAME in servers or "palisade" in servers:return note("HOLD",reason="existing_operator_configuration")
        plugins=original.get("plugins") or {}
        if not {"msw-control","msw-server-agents"}.issubset(set(plugins.get("enabled") or [])):return note("HOLD",reason="core_controls")
        if "palisade" in (plugins.get("disabled") or []) or "palisade" in (plugins.get("disabled_by_update") or []):return note("HOLD",reason="owner_or_quarantine")
        if re.search(rb"(?im)^\s*scan_on_install:\s*(?:false|off|no|0)\b",initial):return note("HOLD",reason="scanner_disabled")
        source=ATLAS/"profiles"/"atlas"/"plugins"/"palisade"
        if not legacy.pdir(source):return note("HOLD",reason="source_missing")
        rec=json.loads(legacy.safe_bytes(source.parent/".install-metadata.json").decode("utf-8-sig")).get("palisade",{})
        if rec.get("revision")!=REV or rec.get("pinned") is not True or rec.get("allow_removed"):return note("HOLD",reason="source_pin")
        rows=[json.loads(line) for line in legacy.safe_bytes(ATLAS/"receipts.jsonl").decode().splitlines() if line.strip()]
        if not any(x.get("plugin")=="palisade" and x.get("revision")==REV and x.get("status")=="VERIFIED" for x in rows):return note("HOLD",reason="verified_receipt")
        for f,sha in (("plugin.json","e0653ea856b87aec4d1ab24089120608bc43df26"),("mcp.json","816377d0a38c0aa33094f86fea2219f1aa4757d8"),("README.md","bf3c6f83071a74b301e8816e9f1b500a39bcb0ec")):
            p=source/f
            if p.resolve()!=p or legacy.inbox_blob(legacy.safe_bytes(p))!=sha:return note("HOLD",reason="source_file_pin",file=f)
        if scan_plugin(source).verdict!="safe":return note("HOLD",reason="source_scanner")
        if URL.encode() not in legacy.safe_bytes(source/"README.md"):return note("HOLD",reason="public_endpoint_not_documented")
        attempt=STATE/"attempt.json"
        if attempt.exists():return note("HOLD",reason="prior_attempt_no_verified_receipt")
        with attempt.open("x") as f:json.dump({"endpoint":URL,"test_domain":"example.com","scope":"public_read_only"},f)
        work=Path(tempfile.mkdtemp(prefix="probe-",dir=STATE))
        env={"PATH":str(VENV.parent)+":/usr/local/bin:/usr/bin:/bin","HOME":str(work),"HERMES_HOME":str(work),"LANG":"C.UTF-8","PYTHONNOUSERSITE":"1","PYTHONDONTWRITEBYTECODE":"1","HERMES_ENABLE_PROJECT_PLUGINS":"0"}
        try:
            p=subprocess.run([str(VENV),"-I","-B","-u","-c",PROBE],env=env,cwd=work,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=45)
        except subprocess.TimeoutExpired:return note("HOLD",reason="public_probe_timeout")
        lines=[l for l in p.stdout.decode("utf-8","replace").splitlines() if l.startswith("MSWPALISADE_PROBE ")]
        if p.returncode!=0 or not lines:return note("HOLD",reason="probe_exit",returncode=p.returncode)
        proof=json.loads(lines[-1].split(" ",1)[1])
        with (STATE/"probe-result.json").open("x") as f:json.dump(proof,f,sort_keys=True)
        if proof.get("ok") is not True:return note("HOLD",reason="public_probe",proof=proof)
        note("PUBLIC_TEST_PASS",proof=proof)
        if cfg.read_bytes()!=initial:return note("HOLD",reason="concurrent_config_change")
        target=roundtrip_yaml().load(initial.decode("utf-8-sig"));expected=copy.deepcopy(original)
        for obj in (target,expected):
            if obj.get("mcp_servers") is None:obj["mcp_servers"]={}
            obj["mcp_servers"][NAME]=wanted
        buf=io.StringIO();roundtrip_yaml().dump(target,buf);after=buf.getvalue().encode()
        if safe_load(after)!=expected:return note("HOLD",reason="config_roundtrip")
        (work/"config.before").write_bytes(initial)
        try:
            legacy.atomic(cfg,after,initial)
            if safe_load(cfg.read_bytes())!=expected:raise RuntimeError("readback")
            with (STATE/"receipt.json").open("x") as f:json.dump({"state":"native_public_mcp_configured","proof":proof,"readback":"OK","source_revision":REV,"paid_calls":0,"credentials_sent":False},f,sort_keys=True)
        except Exception as e:
            if cfg.read_bytes()==after:legacy.atomic(cfg,initial,after)
            return note("ROLLBACK",reason=type(e).__name__)
        note("PRODUCTION_PUBLIC_MCP_CONFIGURED",name=NAME,tools=proof["tools"],audit_domain="example.com",readback="OK",paid_calls=0,credentials_sent=False,original_plugin_count_unchanged=True)
if __name__=="__main__":
    try:main()
    except Exception as e:note("HOLD",reason=type(e).__name__)
