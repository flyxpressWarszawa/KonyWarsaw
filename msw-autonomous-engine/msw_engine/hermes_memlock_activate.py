"""MSW MemLock: one-time conservative activation of the previously staged pinned plugin.

No downloads, dependency installation, paid routes, provider calls, or secret reads.
Fail closed for custom/external MemLock configuration, revoked/disabled names,
checksum mismatches, scanner warnings, load errors, or concurrent edits.
"""
from __future__ import annotations

import copy
import fcntl
import hashlib
import io
import json
import os
import re
import shutil
import stat
import tempfile
from pathlib import Path

BASE=Path("/var/data/msw-hermes")
HOME=BASE/"home"
ATLAS=BASE/"atlas-20261214-a2"
STATE=BASE/"msw-atlas-memlock-20261214-r1"
SERVICE="srv-dbltdb9srm7s73ec0v00"
NAME="memlock"
REV="123b9fd252d6fc2c9c7c4f254164915874aa54d5"
PINS={
    "plugin.yaml":"b13806ece3cc03f636b9aeaf90401861a11c0d22",
    "__init__.py":"f4818e4f7964e490c2cef1ef7dc88f6497d5e494",
    "config.yaml":"d3a3230110b06c5aeb2a70e7680fc7bf25a71c80",
    "LICENSE":"734264a49f83ac485e1e6c2327cedc0bd585632e",
}

class Hold(Exception):
    pass

def need(ok,reason):
    if not ok:
        raise Hold(reason)

def note(status,**details):
    print("MSWMEMLOCK",status,json.dumps(details,sort_keys=True,ensure_ascii=True,separators=(",",":"))[:650],flush=True)

def read(path,limit=8000000):
    st=path.lstat()
    need(stat.S_ISREG(st.st_mode) and not path.is_symlink() and st.st_size<=limit and st.st_nlink==1,"unsafe_file")
    return path.read_bytes()

def blob(b):
    return hashlib.sha1(b"blob "+str(len(b)).encode()+b"\0"+b).hexdigest()

def validate_config(initial):
    cfg=initial.get("memlock") or {}
    need(isinstance(cfg,dict),"custom_config")
    for key in ("mcp_command","alert_script","preference_adapter","adapter_dsn","adapter_db_path"):
        need(cfg.get(key) in (None,"",False,()),"external_config_"+key)
    for key in ("reverse_audit",):
        need(cfg.get(key) in (None,False),"reverse_audit")
    need(cfg.get("detection","keyword")=="keyword","semantic_detector")
    need(cfg.get("inject","on-drift")=="on-drift","inject_mode")
    for key in ("MEMLOCK_MCP_COMMAND","MEMLOCK_ALERT_SCRIPT"):
        need(not os.environ.get(key),"external_env")

def run_once():
    if os.environ.get("RENDER_SERVICE_ID")!=SERVICE:
        return
    # -I isolates sys.path; load the pinned local helper file by exact sibling path.
    from importlib.util import module_from_spec,spec_from_file_location
    helper=Path(__file__).resolve().with_name("hermes_legacy_activate.py")
    need(helper.is_file() and not helper.is_symlink(),"helpers")
    spec=spec_from_file_location("msw_legacy_helpers",helper)
    need(spec is not None and spec.loader is not None,"helper_loader")
    common=module_from_spec(spec)
    spec.loader.exec_module(common)
    from hermes_yaml import safe_load,roundtrip_yaml
    from tools.plugin_guard import scan_plugin,PLUGIN_SCANNER_VERSION
    from pm.plugins_state import read_home_selection
    os.umask(0o077)
    need(BASE.is_dir() and HOME.is_dir() and not BASE.is_symlink() and not HOME.is_symlink(),"paths")
    need(STATE.resolve()==STATE,"state_path")
    STATE.mkdir(mode=0o700,exist_ok=True)
    need(STATE.stat().st_uid==os.geteuid() and not STATE.stat().st_mode&0o077,"state_permissions")
    fd=os.open(STATE/"lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"w") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        receipt_path=STATE/"receipt.json"
        config=HOME/"config.yaml"
        plugins=HOME/"plugins"
        metadata=plugins/".install-metadata.json"
        need(plugins.is_dir() and not plugins.is_symlink() and not config.is_symlink() and not metadata.is_symlink(),"profile")
        original=read(config)
        metaraw=read(metadata)
        initial=safe_load(original)
        need(isinstance(initial,dict) and isinstance(initial.get("plugins"),dict),"config")
        pl=initial["plugins"]
        enabled=pl.get("enabled") or []
        need(isinstance(enabled,list) and isinstance(pl.get("disabled") or [],list),"plugin_selection")
        if receipt_path.exists():
            receipt=json.loads(read(receipt_path))
            if receipt.get("state")=="configured_enabled" and NAME in enabled and (plugins/NAME).is_dir():
                note("DONE",reason="existing_verified_receipt",name=NAME)
            else:
                note("HOLD",reason="prior_receipt_drift",name=NAME)
            return
        need(NAME not in enabled and NAME not in (pl.get("disabled") or []) and NAME not in (pl.get("disabled_by_update") or []) and NAME not in (pl.get("entries") or {}),"owner_selection")
        need(not os.path.lexists(plugins/NAME),"already_installed")
        need(not re.search(rb"(?im)^\s*scan_on_install:\s*(?:false|no|off|0)\b",original),"scanner_disabled")
        validate_config(initial)
        src=ATLAS/"profiles"/"atlas"/"plugins"/NAME
        need(src.is_dir() and not src.is_symlink() and src.resolve()==src,"source")
        receipts=read(ATLAS/"receipts.jsonl",5000000).decode().splitlines()
        need(any(json.loads(line).get("plugin")==NAME and json.loads(line).get("status")=="VERIFIED" and json.loads(line).get("revision")==REV for line in receipts if line.strip()),"atlas_verification")
        remote_meta=json.loads(read(src.parent/".install-metadata.json").decode("utf-8-sig"))
        rec=remote_meta.get(NAME,{})
        need(rec.get("revision")==REV and rec.get("pinned") is True and not rec.get("allow_removed"),"source_revision")
        for filename,digest in PINS.items():
            src_file=src/filename
            need(src_file.is_file() and src_file.resolve()==src_file and blob(read(src_file))==digest,"pin_"+filename)
        manifest=safe_load(read(src/"plugin.yaml"))
        need(isinstance(manifest,dict) and manifest.get("name")==NAME and str(manifest.get("version"))=="0.5.1","manifest")
        need(set(manifest.get("provides_hooks") or [])=={"pre_llm_call","on_session_start","on_session_end"},"hooks")
        need((manifest.get("provides_tools") or [])==["guard_pin"],"tools")
        verdict=scan_plugin(src)
        need(verdict.verdict=="safe","scanner_"+verdict.verdict)
        source_hash=common.digest_folder(src)
        ok,why,registered=common.test(NAME,src,rec)
        need(ok and registered>=4,"isolated_registration_"+re.sub(r"[^a-zA-Z0-9_.-]","_",str(why))[:55])
        need(common.digest_folder(src)==source_hash,"source_drift")
        work=Path(tempfile.mkdtemp(prefix="memlock-",dir=STATE))
        stage=work/NAME
        shutil.copytree(src,stage,ignore=shutil.ignore_patterns(".git","__pycache__","*.pyc"))
        need(common.digest_folder(stage)==source_hash and scan_plugin(stage).verdict=="safe","staging")
        target=roundtrip_yaml().load(original.decode("utf-8-sig"))
        expected=copy.deepcopy(initial)
        for obj in (target,expected):
            obj["plugins"]["enabled"]=enabled+[NAME]
            if obj["plugins"].get("entries") is None:
                obj["plugins"]["entries"]={}
            obj["plugins"]["entries"][NAME]={"granted_capabilities":[],"allow_tool_override":False}
        buf=io.StringIO()
        roundtrip_yaml().dump(target,buf)
        new_config=buf.getvalue().encode()
        need(safe_load(new_config)==expected,"yaml_roundtrip")
        meta=json.loads(metaraw.decode("utf-8-sig"))
        need(NAME not in meta,"metadata_conflict")
        new_meta=dict(meta)
        new_meta[NAME]=rec
        new_meta_bytes=json.dumps(new_meta,ensure_ascii=False,sort_keys=True).encode()
        (work/"config.before").write_bytes(original)
        (work/"metadata.before").write_bytes(metaraw)
        note("TEST_PASS",name=NAME,version="0.5.1",scanner=PLUGIN_SCANNER_VERSION,registered=registered,source_pinned=True)
        moved=False
        try:
            need(config.read_bytes()==original and metadata.read_bytes()==metaraw and not os.path.lexists(plugins/NAME),"concurrent_change")
            os.rename(stage,plugins/NAME)
            moved=True
            common.atomic(metadata,new_meta_bytes,metaraw)
            common.atomic(config,new_config,original)
            current=read_home_selection(HOME).get("plugins",{})
            need(NAME in (current.get("enabled") or []) and safe_load(read(config))==expected and json.loads(read(metadata))==new_meta and common.digest_folder(plugins/NAME)==source_hash,"readback")
            payload={"name":NAME,"version":"0.5.1","state":"configured_enabled","source_revision":REV,"source_tree_sha256":source_hash,"registered":registered,"readback":"OK","mode":"local_default_on_drift","external_calls":0,"purchases":0}
            with receipt_path.open("x",encoding="utf-8") as file:
                file.write(json.dumps(payload,sort_keys=True)+"\n")
                file.flush()
                os.fsync(file.fileno())
        except Exception as err:
            restored_config=False
            restored_meta=False
            try:
                if config.read_bytes()==new_config:
                    common.atomic(config,original,new_config)
                restored_config=config.read_bytes()==original
                if restored_config and metadata.read_bytes()==new_meta_bytes:
                    common.atomic(metadata,metaraw,new_meta_bytes)
                restored_meta=metadata.read_bytes()==metaraw
                if moved and restored_config and restored_meta and common.digest_folder(plugins/NAME)==source_hash:
                    os.rename(plugins/NAME,work/"rolled_back_memlock")
            except Exception:
                note("HOLD",name=NAME,reason="rollback_requires_review")
            note("ROLLBACK",name=NAME,reason=type(err).__name__,config_restored=restored_config,metadata_restored=restored_meta)
            return
        note("PRODUCTION_ENABLED",name=NAME,version="0.5.1",registered=registered,readback="OK",other_settings_preserved=True)

if __name__=="__main__":
    try:
        run_once()
    except Hold as exc:
        note("HOLD",name=NAME,reason=str(exc)[:96])
    except Exception as exc:
        note("STOP",name=NAME,reason=type(exc).__name__)
