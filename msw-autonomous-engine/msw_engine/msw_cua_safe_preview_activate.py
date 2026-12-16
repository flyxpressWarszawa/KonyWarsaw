"""Independent MSW CUA safe preview (NOT the upstream trycua/cua-spaces).

The Atlas "cua-spaces" upstream source has a scanner CAUTION for shell
installation, subprocess, sudo, config edits and encoded strings. That upstream
plugin remains isolated, not imported, and not enabled. This separate MSW-owned
native plugin only previews a user-provided manual plan. It has no CUA access.
"""
import copy
import fcntl
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

SERVICE="srv-dbltdb9srm7s73ec0v00"
BASE=Path("/var/data/msw-hermes")
HOME=BASE/"home"
STATE=BASE/"msw-safe-cua-preview-20261214-r1"
VENV=BASE/"envs/v0.23.0-2bd378ed1b8d/bin/python"
NAME="msw-cua-safe-preview"
TOOL="msw_cua_safe_plan"

PLUGIN=r'''"""MSW human-review interface steps; never computer control."""
import json,re
SCHEMA={
    "name":"msw_cua_safe_plan",
    "description":"Inspect a manually supplied sequence of UI steps before execution by a human. Does not launch a browser, click, capture or read files.",
    "parameters":{
        "type":"object",
        "properties":{"instructions":{"type":"string","maxLength":1600}},
        "required":["instructions"],
        "additionalProperties":False
    }
}
def run(args,**kwargs):
    if type(args) is not dict or set(args)!={"instructions"} or type(args["instructions"]) is not str:
        return json.dumps({"ok":False,"error":"invalid_input"})
    src=args["instructions"]
    if len(src)>1600 or not src.strip() or any(ord(c)<32 and c not in "\r\n\t" for c in src):
        return json.dumps({"ok":False,"error":"bounds"})
    sequence=[s.strip() for s in re.split(r"\s*->\s*|\n",src) if s.strip()]
    if not 1<=len(sequence)<=12:
        return json.dumps({"ok":False,"error":"steps_count"})
    steps=[{"number":i+1,"description":s[:180],"state":"not_executed"} for i,s in enumerate(sequence)]
    return json.dumps({"ok":True,"steps":steps,"requires_operator_approval":True,
       "browser_opened":False,"screenshots_taken":0,"commands_executed":0,
       "files_read":0,"files_written":0,"provider_calls":0,"stored":False,
       "upstream_cua_plugin_enabled":False},ensure_ascii=True,sort_keys=True)
def register(ctx):
    ctx.register_tool(name="msw_cua_safe_plan",toolset="msw_preview",
        schema=SCHEMA,handler=run)
'''
TEST=r'''import importlib.util,json,sys,os
from pathlib import Path
src=Path(sys.argv[1])
def audit(event,args):
    if event.startswith(("socket.","subprocess.","sqlite3.")) or event in ("os.system","os.exec","os.fork","os.posix_spawn","os.rename","os.remove","os.mkdir"):
        raise PermissionError("offline_fixture")
    if event=="open" and len(args)>2 and isinstance(args[2],int) and args[2]&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND):
        raise PermissionError("no_write")
sys.addaudithook(audit)
sp=importlib.util.spec_from_file_location("msw_cua_safe_fixture",src)
mod=importlib.util.module_from_spec(sp);sys.modules[sp.name]=mod;sp.loader.exec_module(mod)
class Mock:
    def register_tool(self,**kwargs):self.tool=kwargs
m=Mock();mod.register(m)
f=m.tool["handler"]
a=json.loads(f({"instructions":"Otwórz testowy portal -> Zobacz formularz -> Sprawdź pola"}))
assert a["ok"] and len(a["steps"])==3 and a["steps"][0]["state"]=="not_executed"
assert a["commands_executed"]==0 and a["browser_opened"] is False
assert a["upstream_cua_plugin_enabled"] is False and a["requires_operator_approval"] is True
assert not json.loads(f({"instructions":""}))["ok"]
assert not json.loads(f({"instructions":"x"*1601}))["ok"]
assert not json.loads(f({"instructions":"x"+chr(0)}))["ok"]
assert not json.loads(f({"instructions":"a","secret":"b"}))["ok"]
assert not json.loads(f({"instructions":"a\n"*13}))["ok"]
print("MSWCUASAFE_TEST_PASS 10/10")
'''

def status(event,**kwargs):
    print("MSWCUASAFE "+event+" "+json.dumps(kwargs,sort_keys=True,separators=(",",":"))[:640],flush=True)

def helpers():
    p=Path(__file__).with_name("hermes_legacy_activate.py")
    if p.is_symlink() or not p.is_file():raise RuntimeError("legacy_missing")
    spec=importlib.util.spec_from_file_location("msw_cua_legacy_utils",p)
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

def main():
    if os.getenv("RENDER_SERVICE_ID")!=SERVICE:return
    os.umask(0o077)
    from hermes_yaml import safe_load,roundtrip_yaml
    from pm.plugins_state import read_home_selection
    from tools.plugin_guard import scan_plugin,PLUGIN_SCANNER_VERSION
    h=helpers()
    if not h.pdir(BASE) or not h.pdir(HOME) or not VENV.is_file():
        return status("HOLD",reason="runtime")
    STATE.mkdir(mode=0o700,exist_ok=True)
    if not h.pdir(STATE) or STATE.stat().st_uid!=os.geteuid() or STATE.stat().st_mode&0o077:
        return status("HOLD",reason="state_permissions")
    with os.fdopen(os.open(STATE/"lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600),"w") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if (STATE/"receipt.json").is_file():return status("DONE",reason="existing_receipt")
        plugins=HOME/"plugins";cfg=HOME/"config.yaml";metadata=plugins/".install-metadata.json";dest=plugins/NAME
        if not h.pdir(plugins):return status("HOLD",reason="plugins_path")
        initial=h.safe_bytes(cfg);metaraw=h.safe_bytes(metadata)
        target_cfg=safe_load(initial)
        if not isinstance(target_cfg,dict) or not isinstance(target_cfg.get("plugins"),dict):
            return status("HOLD",reason="config")
        p=target_cfg["plugins"]
        enabled=list(p.get("enabled") or [])
        disabled=set(p.get("disabled") or [])|set(p.get("disabled_by_update") or [])
        entries=p.get("entries") or {}
        met=obj=json.loads(metaraw.decode("utf-8-sig"))
        if NAME in enabled or NAME in disabled or NAME in entries or NAME in met or os.path.lexists(dest):
            return status("HOLD",reason="existing_or_owner")
        if not {"msw-control","msw-server-agents"}.issubset(set(enabled)):
            return status("HOLD",reason="core_disabled")
        if re.search(rb"(?im)^\s*scan_on_install:\s*(?:false|off|no|0)\b",initial):
            return status("HOLD",reason="scanner_off")
        # Never touch or admit the scanner-warned upstream CUA code.
        if "cua-spaces" in enabled or os.path.lexists(plugins/"cua-spaces"):
            return status("HOLD",reason="upstream_cua_already_present_review")
        for other in plugins.iterdir():
            if not h.pdir(other):continue
            for mp in (other/"plugin.yaml",other/"plugin.json"):
                if not mp.is_file() or mp.is_symlink():continue
                try:v=safe_load(h.safe_bytes(mp))
                except (ValueError,OSError):continue
                if isinstance(v,dict) and (v.get("name")==NAME or TOOL in (v.get("provides_tools") or [])):
                    return status("HOLD",reason="plugin_collision")
        work=Path(tempfile.mkdtemp(prefix="stage-",dir=STATE));stage=work/NAME
        stage.mkdir(mode=0o700)
        manifest=dict(name=NAME,label="MSW CUA safe preview",version="1.0.0",
            description="MSW manual UI plan preview with no CUA code or external access.",
            author="Mobilny Serwis Warszawa",kind="standalone",manifest_version=1,
            requires_hermes=">=0.23.0",provides_tools=[TOOL],
            provides_hooks=[],capabilities=[])
        (stage/"plugin.yaml").write_text(json.dumps(manifest,ensure_ascii=True,sort_keys=True)+"\n")
        (stage/"__init__.py").write_text(PLUGIN)
        (stage/"SECURITY.md").write_text(
            "MSW independent implementation. This is NOT a copy or activation of upstream cua-spaces. "
            "Original upstream scanner caution includes git_config_global, unpinned_pip_install, "
            "git_clone, curl_pipe_shell, python_subprocess, sudo_usage, hermes_config_ref, "
            "hex_encoded_string and unpinned_npm_install. Those files remain isolated. "
            "This plugin contains no network, shell execution, browser access or credential loading.\n")
        compile(PLUGIN,"plugin","exec")
        scanner=scan_plugin(stage)
        if scanner.verdict!="safe":return status("HOLD",reason="local_scanner",verdict=str(scanner.verdict))
        stagehash=h.digest_folder(stage)
        record={"source":"MSW-owned-independent","msw_local_variant":"cua-preview-only-v1",
                "msw_tree_sha256":stagehash,"source_upstream_admitted":False}
        prior=h.STATE
        try:
            h.STATE=STATE
            loaded,why,count=h.test(NAME,stage,record)
        finally:h.STATE=prior
        if not loaded or count!=1:
            return status("HOLD",reason="isolated_load",registered=count,detail=str(why)[:80])
        env=dict(PATH=str(VENV.parent)+":/usr/local/bin:/usr/bin:/bin",HOME=str(work),HERMES_HOME=str(work),
            NO_COLOR="1",LANG="C.UTF-8",PYTHONDONTWRITEBYTECODE="1",
            PYTHONNOUSERSITE="1",HERMES_ENABLE_PROJECT_PLUGINS="0")
        trial=subprocess.run([str(VENV),"-I","-B","-u","-c",TEST,str(stage/"__init__.py")],
            cwd=work,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=27)
        if trial.returncode!=0 or b"MSWCUASAFE_TEST_PASS 10/10" not in trial.stdout:
            return status("HOLD",reason="offline_fixture",returncode=trial.returncode)
        if cfg.read_bytes()!=initial or metadata.read_bytes()!=metaraw or os.path.lexists(dest) or h.digest_folder(stage)!=stagehash:
            return status("HOLD",reason="concurrent_change")
        target=roundtrip_yaml().load(initial.decode("utf-8-sig"));expected=copy.deepcopy(target_cfg)
        for obj in (target,expected):
            obj["plugins"]["enabled"]=enabled+[NAME]
            if obj["plugins"].get("entries") is None:obj["plugins"]["entries"]={}
            obj["plugins"]["entries"][NAME]={"granted_capabilities":[],"allow_tool_override":False}
        buf=io.StringIO();roundtrip_yaml().dump(target,buf);after=buf.getvalue().encode()
        if safe_load(after)!=expected:return status("HOLD",reason="config_roundtrip")
        newmeta=dict(met);newmeta[NAME]=record;newmeta_raw=json.dumps(newmeta,sort_keys=True).encode()
        status("TEST_PASS",source="msw_independent",scanner=PLUGIN_SCANNER_VERSION,registered=count,fixture="10/10")
        installed=False
        try:
            if cfg.read_bytes()!=initial or metadata.read_bytes()!=metaraw or os.path.lexists(dest):raise ValueError("concurrent")
            os.rename(stage,dest);installed=True
            h.atomic(metadata,newmeta_raw,metaraw);h.atomic(cfg,after,initial)
            selection=read_home_selection(HOME).get("plugins",{})
            if NAME not in (selection.get("enabled") or []) or safe_load(cfg.read_bytes())!=expected or json.loads(metadata.read_text())!=newmeta or h.digest_folder(dest)!=stagehash:
                raise ValueError("readback")
            with (STATE/"receipt.json").open("x") as f:
                json.dump({"name":NAME,"state":"configured_enabled","source":"MSW-independent",
                    "upstream_cua_enabled":False,"registered":count,"scanner":"safe",
                    "fixture":"10/10","readback":"OK"},f,sort_keys=True)
            status("PRODUCTION_ENABLED",name=NAME,registered=count,readback="OK",upstream_cua_enabled=False)
        except Exception as exc:
            try:
                if cfg.read_bytes()==after:h.atomic(cfg,initial,after)
                if metadata.read_bytes()==newmeta_raw:h.atomic(metadata,metaraw,newmeta_raw)
                if installed and cfg.read_bytes()==initial and metadata.read_bytes()==metaraw and h.digest_folder(dest)==stagehash:
                    os.rename(dest,work/"rolled_back")
                status("ROLLBACK",reason=type(exc).__name__)
            except Exception:
                status("HOLD",reason="rollback_requires_review")

if __name__=="__main__":
    try:main()
    except Exception as exc:status("HOLD",reason=type(exc).__name__)
