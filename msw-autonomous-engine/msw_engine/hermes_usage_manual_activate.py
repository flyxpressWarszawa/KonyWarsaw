"""Activate a restricted, local Hermes Usage Hook variant with explicit source pins.

Source: chenwei791129/hermes-usage-hook at b38db7505e097c656c8a66349e6277fde0a4b7e8
The original automatically appends provider quotas and may perform network
fetches. This independently implemented MIT-attributed MSW adaptation DOES NOT.
It captures aggregate token counts in process memory, only on model events,
and exposes a manual command. No reply modification, external calls or reset.
"""
import copy
import fcntl
import hashlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

BASE=Path("/var/data/msw-hermes")
HOME=BASE/"home"
ATLAS=BASE/"atlas-20261214-a2"
STATE=BASE/"msw-atlas-usagehook-local-20261214-r1"
SERVICE="srv-dbltdb9srm7s73ec0v00"
NAME="hermes-usage-hook"
REV="b38db7505e097c656c8a66349e6277fde0a4b7e8"
PINS={"plugin.yaml":"20eab15e535150cebef1eb0dbd840c69f137c0bb","__init__.py":"4f93f8747e15c53421ecce9977d26937e280a9ca"}
CODE=r'''"""MSW reduced Hermes Usage Hook (Chen-Wei Sun, MIT).
Process-local token counts only. No provider quotas, credentials or message footer.
"""
import json
import time
from collections import deque
from threading import RLock

_lock=RLock()
_events=deque(maxlen=10000)
_total=0
_dropped=0

def _safe(v):
    return v if type(v) is int and 0<=v<=1000000000 else 0

def _record(**kwargs):
    global _total,_dropped
    usage=kwargs.get('usage')
    if type(usage) is not dict:
        return
    a=_safe(usage.get('prompt_tokens')) or _safe(usage.get('input_tokens'))
    b=_safe(usage.get('output_tokens'))
    c=_safe(usage.get('total_tokens')) or a+b
    if not any((a,b,c)):
        return
    with _lock:
        if len(_events)==10000:
            _dropped+=1
        _events.append((time.monotonic(),c))
        _total+=1

def _summary(raw_args=''):
    now=time.monotonic()
    with _lock:
        s5=sum(1 for t,c in _events if now-t<=18000)
        s7=sum(1 for t,c in _events if now-t<=604800)
        t5=sum(c for t,c in _events if now-t<=18000)
        t7=sum(c for t,c in _events if now-t<=604800)
        return json.dumps({'mode':'manual_local_usage_only','scope':'current_worker_process','events_seen':_total,
            'samples_buffered':len(_events),'samples_evicted':_dropped,
            'window_5h':{'observed_calls':s5,'observed_tokens':t5},
            'window_7d':{'observed_calls':s7,'observed_tokens':t7},
            'provider_quota':'not_available','provider_account_calls':0,
            'automatic_reply_footer':False,'automatic_reset':False,'external_calls':0},sort_keys=True)

def register(ctx):
    ctx.register_hook('post_api_request',_record)
    ctx.register_command('usagehook',_summary,
        description='MSW: manual local token counts, no provider quota or automatic footer.',args_hint='')
'''
FIXTURE=r'''import json,sys,os
from pathlib import Path
data=Path(sys.argv[1]).read_bytes()
def deny(event,args):
    if event.startswith(('socket.','subprocess.')) or event in ('os.system','os.fork','os.exec','os.posix_spawn','os.rename','os.remove','os.mkdir'):
        raise PermissionError('offline_test')
    if event=='open' and len(args)>2 and isinstance(args[2],int) and args[2]&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND):
        raise PermissionError('write_test')
sys.addaudithook(deny)
scope={'__name__':'usagehook_fixture'}
exec(compile(data,'usagehook','exec'),scope)
class C:
    def __init__(self):self.h={};self.c={}
    def register_hook(self,n,f):self.h[n]=f
    def register_command(self,n,f,**kw):self.c[n]=f
ctx=C();scope['register'](ctx)
assert list(ctx.h)==['post_api_request'] and list(ctx.c)==['usagehook']
cmd=ctx.c['usagehook'];rec=ctx.h['post_api_request']
assert json.loads(cmd())['events_seen']==0
rec(usage={'input_tokens':2,'output_tokens':3},prompt='SECRET_MARKER',model='PRIVATE_MODEL')
r=json.loads(cmd())
assert r['events_seen']==1 and r['window_5h']['observed_tokens']==5
assert r['provider_account_calls']==0 and r['automatic_reply_footer'] is False
rec(usage={'prompt_tokens':4,'output_tokens':1,'total_tokens':7})
assert json.loads(cmd())['events_seen']==2 and json.loads(cmd())['window_5h']['observed_tokens']==12
rec(usage=None);rec(usage={'output_tokens':-1});rec(usage={'total_tokens':True})
r=json.loads(cmd())
assert r['events_seen']==2 and 'SECRET_MARKER' not in cmd() and 'PRIVATE_MODEL' not in cmd()
assert r['external_calls']==0 and r['provider_quota']=='not_available'
print('MSWUSAGEHOOK_FIXTURE_OK 10/10')
'''
LICENSE="""MIT License

Copyright (c) 2026 Chen-Wei Sun

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS
OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

def note(event,**kwargs):
    print("MSWUSAGEHOOK "+event+" "+json.dumps(kwargs,sort_keys=True,separators=(",",":"))[:650],flush=True)

def gitblob(data):
    return hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()

def safe_legacy():
    source=Path(__file__).with_name("hermes_legacy_activate.py")
    if not source.is_file() or source.is_symlink():
        raise ValueError("legacy_missing")
    spec=importlib.util.spec_from_file_location("msw_legacy_usagehook_helpers",str(source))
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

def main():
    if os.getenv("RENDER_SERVICE_ID")!=SERVICE:
        return
    os.umask(0o077)
    legacy=safe_legacy()
    from hermes_yaml import safe_load,roundtrip_yaml
    from pm.plugins_state import read_home_selection
    from tools.plugin_guard import scan_plugin,PLUGIN_SCANNER_VERSION
    if not legacy.pdir(BASE) or not legacy.pdir(HOME) or not legacy.VENV.is_file():
        return note("HOLD",reason="runtime_paths")
    STATE.mkdir(mode=0o700,exist_ok=True)
    if not legacy.pdir(STATE) or STATE.stat().st_uid!=os.geteuid() or STATE.stat().st_mode&0o077:
        return note("HOLD",reason="state_permissions")
    with os.fdopen(os.open(STATE/"lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600),"w") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if (STATE/"receipt.json").is_file():
            return note("DONE",reason="existing_verified_receipt")
        plugins=HOME/"plugins";cfg=HOME/"config.yaml";metadata=plugins/".install-metadata.json"
        if not legacy.pdir(plugins):
            return note("HOLD",reason="plugin_paths")
        initial=legacy.safe_bytes(cfg);metaraw=legacy.safe_bytes(metadata)
        target_cfg=safe_load(initial)
        if not isinstance(target_cfg,dict) or not isinstance(target_cfg.get("plugins"),dict):
            return note("HOLD",reason="config")
        p=target_cfg["plugins"]
        enabled=list(p.get("enabled") or [])
        disabled=list(p.get("disabled") or [])
        entries=p.get("entries") or {}
        if NAME in enabled or NAME in disabled or NAME in (p.get("disabled_by_update") or []) or NAME in entries or NAME in json.loads(metaraw) or os.path.lexists(plugins/NAME):
            return note("HOLD",reason="already_present_or_owner_setting")
        if "msw-control" not in enabled or "msw-server-agents" not in enabled:
            return note("HOLD",reason="required_controls")
        if re.search(rb"(?im)^\s*scan_on_install:\s*(false|no|off|0)\b",initial):
            return note("HOLD",reason="scanner_off")
        receipts=[]
        for line in legacy.safe_bytes(ATLAS/"receipts.jsonl").decode().splitlines():
            if line.strip():
                receipts.append(json.loads(line))
        if not any(x.get("plugin")==NAME and x.get("status")=="VERIFIED" and x.get("revision")==REV for x in receipts):
            return note("HOLD",reason="atlas_receipt")
        src=ATLAS/"profiles"/"atlas"/"plugins"/NAME
        if not legacy.pdir(src):
            return note("HOLD",reason="source_folder")
        staged=json.loads(legacy.safe_bytes(src.parent/".install-metadata.json").decode("utf-8-sig"))
        rec=staged.get(NAME,{})
        if rec.get("revision")!=REV or rec.get("pinned") is not True or rec.get("allow_removed"):
            return note("HOLD",reason="source_revision")
        for filename,pin in PINS.items():
            f=src/filename
            if f.resolve()!=f or gitblob(legacy.safe_bytes(f))!=pin:
                return note("HOLD",reason="source_pin",file=filename)
        if scan_plugin(src).verdict!="safe":
            return note("HOLD",reason="upstream_scan")
        if safe_load(legacy.safe_bytes(src/"plugin.yaml")).get("name")!=NAME:
            return note("HOLD",reason="manifest_name")
        dest=plugins/NAME
        for other in plugins.iterdir():
            if not legacy.pdir(other):continue
            for mp in (other/"plugin.yaml",other/"plugin.json"):
                if not mp.is_file() or mp.is_symlink():continue
                try:
                    other_manifest=safe_load(legacy.safe_bytes(mp))
                except (ValueError,OSError):continue
                if isinstance(other_manifest,dict) and (other_manifest.get("name")==NAME or "usagehook" in (other_manifest.get("commands") or [])):
                    return note("HOLD",reason="command_collision")
        manifest={
            "name":NAME,
            "version":"0.6.0+msw.1",
            "description":"MSW restricted manual local usage counters; no provider quota fetch, footer or auto-reset.",
            "author":"Chen-Wei Sun; MSW safe adaptation",
            "license":"MIT",
            "kind":"standalone",
            "manifest_version":1,
            "requires_hermes":">=0.21.0",
            "provides_hooks":["post_api_request"],
            "hooks":["post_api_request"],
            "commands":["usagehook"],
            "provides_commands":["usagehook"],
            "capabilities":[]
        }
        work=Path(tempfile.mkdtemp(prefix="candidate-",dir=STATE))
        stage=work/NAME;stage.mkdir(mode=0o700)
        (stage/"plugin.yaml").write_text(json.dumps(manifest,ensure_ascii=True,indent=2)+"\n")
        (stage/"__init__.py").write_text(CODE)
        (stage/"LICENSE").write_text(LICENSE)
        (stage/"MSW_MODIFICATIONS.md").write_text("Reduced independently implemented manual counters based on Hermes Usage Hook MIT by Chen-Wei Sun; upstream "+REV+". Automatic footer, provider API calls and reset deliberately removed.\n")
        compile(CODE,"__init__.py","exec")
        if scan_plugin(stage).verdict!="safe":
            return note("HOLD",reason="adaptation_scan")
        stage_hash=legacy.digest_folder(stage)
        rec=dict(rec)
        rec.update(msw_local_variant="usagehook-local-counts-v1",msw_upstream_revision=REV,msw_tree_sha256=stage_hash)
        legacy.STATE=STATE
        ok,why,count=legacy.test(NAME,stage,rec)
        if not ok or count<2:
            return note("HOLD",reason="isolated_load",registered=count,detail=str(why)[:80])
        env=dict(PATH=str(legacy.VENV.parent)+":/usr/local/bin:/usr/bin:/bin",HOME=str(work),HERMES_HOME=str(work),LANG="C.UTF-8",PYTHONDONTWRITEBYTECODE="1",NO_COLOR="1",HERMES_ENABLE_PROJECT_PLUGINS="0")
        trial=subprocess.run([str(legacy.VENV),"-I","-B","-u","-c",FIXTURE,str(stage/"__init__.py")],
                             cwd=work,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=27)
        if trial.returncode!=0 or b"MSWUSAGEHOOK_FIXTURE_OK 10/10" not in trial.stdout:
            return note("HOLD",reason="offline_fixture",returncode=trial.returncode)
        if legacy.digest_folder(stage)!=stage_hash or cfg.read_bytes()!=initial or metadata.read_bytes()!=metaraw or os.path.lexists(dest):
            return note("HOLD",reason="concurrent_change")
        obj=roundtrip_yaml().load(initial.decode("utf-8-sig"));expected=copy.deepcopy(target_cfg)
        for t in (obj,expected):
            t["plugins"]["enabled"]=enabled+[NAME]
            if t["plugins"].get("entries") is None:t["plugins"]["entries"]={}
            t["plugins"]["entries"][NAME]={"granted_capabilities":[],"allow_tool_override":False}
        buf=io.StringIO();roundtrip_yaml().dump(obj,buf);after=buf.getvalue().encode()
        if safe_load(after)!=expected:
            return note("HOLD",reason="roundtrip")
        meta=dict(json.loads(metaraw.decode("utf-8-sig")));meta[NAME]=rec
        new_meta=json.dumps(meta,sort_keys=True,ensure_ascii=False).encode()
        (work/"config.before").write_bytes(initial);(work/"metadata.before").write_bytes(metaraw)
        note("TEST_PASS",source_files=len(PINS),registered=count,scanner=PLUGIN_SCANNER_VERSION,fixture="10/10")
        installed=False
        try:
            if cfg.read_bytes()!=initial or metadata.read_bytes()!=metaraw or os.path.lexists(dest):
                raise ValueError("concurrent")
            os.rename(stage,dest);installed=True
            legacy.atomic(metadata,new_meta,metaraw)
            legacy.atomic(cfg,after,initial)
            selection=read_home_selection(HOME).get("plugins",{})
            if NAME not in (selection.get("enabled") or []) or safe_load(cfg.read_bytes())!=expected or json.loads(metadata.read_text())!=meta or legacy.digest_folder(dest)!=stage_hash:
                raise ValueError("readback")
            receipt={"name":NAME,"state":"configured_enabled","version":"0.6.0+msw.1","registered":count,"fixture":"10/10","readback":"OK","mode":"manual_local_only","source_revision":REV}
            with (STATE/"receipt.json").open("x") as f:json.dump(receipt,f,sort_keys=True)
        except Exception as exc:
            try:
                if cfg.read_bytes()==after:legacy.atomic(cfg,initial,after)
                if metadata.read_bytes()==new_meta:legacy.atomic(metadata,metaraw,new_meta)
                if installed and cfg.read_bytes()==initial and metadata.read_bytes()==metaraw and legacy.digest_folder(dest)==stage_hash:
                    os.rename(dest,work/"rolled_back")
                note("ROLLBACK",reason=type(exc).__name__)
            except Exception:
                note("HOLD",reason="rollback_requires_review")
            return
        note("PRODUCTION_ENABLED",name=NAME,mode="manual_local_only",registered=count,readback="OK",other_settings_preserved=True)

if __name__=="__main__":
    try:main()
    except Exception as exc:note("HOLD",reason=type(exc).__name__)
