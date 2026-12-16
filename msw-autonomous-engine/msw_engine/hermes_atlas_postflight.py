"""Read-only final Atlas / CUA readiness proof for production Hermes MSW.

This audit never invokes third-party plugin code, providers, browsers, install
commands, Cua daemons, financial services, network or credentials. It verifies
active configuration, local receipts, pinned CUA manifest and scanner findings.
It records the evidence in a private persistent report under the agent home.
"""
from __future__ import annotations

import collections
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import shutil
import stat
import tempfile
from pathlib import Path

SERVICE="srv-dbltdb9srm7s73ec0v00"
BASE=Path("/var/data/msw-hermes")
HOME=BASE/"home"
ATLAS=BASE/"atlas-20261214-a2"
STATE=BASE/"msw-atlas-postflight-20261214-r1"
HELD = {
 "fish-audio":"SOURCE_CHANGED",
 "mock-review":"CAUTION",
 "agentiker-code-intel":"NEEDS_NEWER_HERMES",
 "agentiker-scout":"NEEDS_NEWER_HERMES",
 "lithermes":"CAUTION",
 "discord-voice":"DANGEROUS",
 "agentiker-plan-follow":"NEEDS_NEWER_HERMES",
 "ai-usage-monitor":"CAUTION",
 "atlara-provider":"NEEDS_NEWER_HERMES",
 "codex-chat-look":"CAUTION",
}
CUA_REV="82bb8d31517d2d1b8f1ef7f64701558dcac8aea9"
CUA_MANIFEST_BLOB="edbabde6294d7b9de55371938b103daafe19ef62"

def log(event,**values):
    print("MSWATLASPOST "+event+" "+json.dumps(values,sort_keys=True,ensure_ascii=True,separators=(",",":"))[:2800],flush=True)

def regular(path:Path,max_size=2000000):
    try:
        s=path.lstat()
        if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or s.st_size>max_size or s.st_mode & 0o022:
            raise ValueError("untrusted_file")
        return path.read_bytes()
    except (OSError,ValueError):
        raise ValueError("unsafe_or_missing_file")

def directory(path:Path):
    try:
        s=path.lstat()
        return stat.S_ISDIR(s.st_mode) and not path.is_symlink() and path.resolve()==path
    except (OSError,RuntimeError,ValueError):
        return False

def main():
    if os.getenv("RENDER_SERVICE_ID")!=SERVICE:
        return
    os.umask(0o077)
    from hermes_yaml import safe_load
    from tools.plugin_guard import scan_plugin, PLUGIN_SCANNER_VERSION
    if not directory(BASE) or not directory(HOME) or not directory(HOME/"plugins"):
        return log("HOLD",reason="runtime_paths")
    STATE.mkdir(mode=0o700,parents=False,exist_ok=True)
    if not directory(STATE) or STATE.stat().st_mode & 0o077:
        return log("HOLD",reason="state_permissions")
    with os.fdopen(os.open(STATE/"lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600),"w") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        cfg_path=HOME/"config.yaml"
        meta_path=HOME/"plugins"/".install-metadata.json"
        before=regular(cfg_path)
        meta_before=regular(meta_path)
        cfg=safe_load(before)
        if not isinstance(cfg,dict) or not isinstance(cfg.get("plugins"),dict):
            return log("HOLD",reason="config_schema")
        p=cfg["plugins"]
        enabled=p.get("enabled") or []
        disabled=p.get("disabled") or []
        quarantine=p.get("disabled_by_update") or []
        if not isinstance(enabled,list) or not isinstance(disabled,list) or not isinstance(quarantine,list):
            return log("HOLD",reason="config_types")
        enabled_names=set(enabled)
        metadata=json.loads(meta_before.decode("utf-8-sig"))
        if not isinstance(metadata,dict):
            return log("HOLD",reason="metadata_schema")
        folders={}
        for path in sorted((HOME/"plugins").iterdir()):
            if not directory(path) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}",path.name):
                continue
            if (path/"plugin.yaml").is_file() or (path/"plugin.json").is_file():
                folders[path.name]=path
        live_names=set(folders)
        active=sorted(live_names & enabled_names)
        inactive=sorted(live_names-enabled_names-set(disabled)-set(quarantine))
        missing_enabled=sorted(enabled_names-live_names)
        msw_variants=sorted(name for name,record in metadata.items()
            if isinstance(record,dict) and isinstance(record.get("msw_local_variant"),str)
            and name in live_names)
        stored_receipts={}
        for name in sorted(live_names):
            if name in metadata:
                data=metadata[name]
                if not isinstance(data,dict):
                    return log("HOLD",reason="metadata_item_type",name=name)
        rows=[json.loads(line) for line in regular(ATLAS/"receipts.jsonl",max_size=2000000).decode().splitlines() if line.strip()]
        receipts={r["plugin"]:r for r in rows if isinstance(r,dict) and isinstance(r.get("plugin"),str)}
        atlas_status=collections.Counter(str(r.get("status")) for r in receipts.values())
        held_report={}
        reviewed_caution={}
        for name,reason in HELD.items():
            r=receipts.get(name)
            actual=str(r.get("status") or "UNKNOWN") if r else "NOT_IN_RECEIPTS"
            if actual!=reason:
                return log("HOLD",reason="held_receipt_drift",name=name,actual=actual)
            if name in active:
                # The original Atlas CAUTION stays recorded. A *separately*
                # reviewed, stripped-down runtime is acceptable only if its
                # pinned source, local scanner and atomic receipt all agree.
                if name!="ai-usage-monitor" or reason!="CAUTION":
                    return log("HOLD",reason="unreviewed_held_plugin_active",name=name)
                record=metadata.get(name,{})
                if not isinstance(record,dict) or record.get("revision")!="60627f37fbfcd576ed930b9853372dfe3f269f43" or record.get("pinned") is not True or record.get("msw_local_variant")!="upstream-dashboard-local-aggregate-v1":
                    return log("HOLD",reason="reviewed_plugin_pin_mismatch",name=name)
                evidence_path=BASE/"atlas-ai-usage-dashboard-20261214-r1"/"receipt.json"
                evidence=json.loads(regular(evidence_path,max_size=40000))
                if (evidence.get("state")!="configured_enabled" or evidence.get("name")!=name
                    or evidence.get("source_revision")!=record["revision"] or evidence.get("readback")!="OK"
                    or evidence.get("tree_sha256")!=record.get("msw_tree_sha256")):
                    return log("HOLD",reason="reviewed_plugin_receipt_mismatch",name=name)
                manifest=safe_load(regular(folders[name]/"plugin.yaml",max_size=16000))
                if not isinstance(manifest,dict) or manifest.get("name")!=name or str(manifest.get("version"))!="0.7.5+msw.1":
                    return log("HOLD",reason="reviewed_plugin_manifest",name=name)
                verdict=scan_plugin(folders[name])
                if verdict.verdict!="safe":
                    return log("HOLD",reason="reviewed_plugin_scanner",name=name,verdict=str(verdict.verdict))
                reviewed_caution[name]={"source_status":actual,"version":"0.7.5+msw.1",
                    "local_variant":record["msw_local_variant"],"readback":"OK",
                    "dashboard_live_access_verified":bool(evidence.get("dashboard_live_access_verified",False))}
                continue
            held_report[name]={"reason":reason,"source_status":actual,"active":False}
        cua_src=ATLAS/"profiles"/"atlas"/"plugins"/"cua-spaces"
        cua={"original_active":("cua-spaces" in active),"original_staged":directory(cua_src),
            "msw_safe_preview_active":("msw-cua-safe-preview" in active)}
        if cua["original_active"]:
            return log("HOLD",reason="unexpected_original_cua_activation")
        if cua["original_staged"]:
            mpath=cua_src/"plugin.yaml"
            data=regular(mpath,max_size=12000)
            sha=hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()
            manifest=safe_load(data)
            meta=ATLAS/"profiles"/"atlas"/"plugins"/".install-metadata.json"
            record=json.loads(regular(meta)).get("cua-spaces",{})
            if record.get("revision")!=CUA_REV or record.get("pinned") is not True or sha!=CUA_MANIFEST_BLOB or not isinstance(manifest,dict) or manifest.get("name")!="cua-spaces":
                return log("HOLD",reason="cua_pin_changed")
            verdict=scan_plugin(cua_src)
            patterns=sorted(set(str(getattr(f,"pattern_id","unknown")) for f in (getattr(verdict,"findings",[]) or [])))
            cua.update(source_revision=CUA_REV,manifest_sha_verified=True,
                scanner_version=PLUGIN_SCANNER_VERSION,source_verdict=str(verdict.verdict),
                source_patterns=patterns[:30],requires_python_dependencies=manifest.get("python_dependencies",[]),
                manifest_kind=manifest.get("kind"),manifest_version=manifest.get("manifest_version"))
        import importlib.util
        sdk=importlib.util.find_spec("cua") is not None
        cli=shutil.which("cua") is not None
        terminal=cfg.get("terminal") or {}
        backend=(terminal.get("backend") if isinstance(terminal,dict) else None)
        cua.update(sdk_importable=bool(sdk),cli_on_path=bool(cli),
            terminal_backend_cua=(backend=="cua"),kvm_device_present=Path("/dev/kvm").exists(),
            existing_space_verified=False,external_cua_calls=0,
            original_production_admission="HOLD" if not cua["original_active"] else "UNEXPECTED",
            next_step=("Use already owned local named Cua Space, review upstream scanner findings "
                "and test the real Cua SDK in a separate sandbox before any backend change."))
        # No passwords, keys, environment values, customer data or model prompts.
        report={"schema":"msw.atlas.postflight.v1",
            "installed_main":len(live_names),
            "configured_enabled_user_plugins":len(active),
            "inactive_main":inactive,
            "enabled_without_plugin_dir":missing_enabled[:40],
            "msw_local_variants_count":len(msw_variants),
            "atlas_entries_recorded":len(receipts),
            "atlas_receipt_statuses":dict(sorted(atlas_status.items())),
            "held_count":len(held_report),"held_plugins":held_report,
            "reviewed_caution_count":len(reviewed_caution),"reviewed_caution_plugins":reviewed_caution,
            "staged_cua_original":cua,
            "safe_preview_active":("msw-cua-safe-preview" in active),
            "no_changes_to_hermes_config":True,"provider_calls":0,"purchases":0}
        if regular(cfg_path)!=before or regular(meta_path)!=meta_before:
            return log("HOLD",reason="concurrent_home_change")
        with tempfile.NamedTemporaryFile(dir=STATE,mode="w",encoding="utf-8",delete=False) as f:
            json.dump(report,f,sort_keys=True,ensure_ascii=False,indent=2)
            f.flush();os.fsync(f.fileno())
            tmp=Path(f.name)
        os.replace(tmp,STATE/"report.json")
        log("COUNTS",installed_main=report["installed_main"],
            enabled_user_plugins=report["configured_enabled_user_plugins"],
            local_compat_variants=report["msw_local_variants_count"],
            main_inactive=len(inactive),atlas_receipts=len(receipts),
            held_count=len(held_report),reviewed_caution=len(reviewed_caution),missing_enabled=len(missing_enabled))
        log("CUA_READINESS",**{k:cua[k] for k in (
            "original_active","original_staged","msw_safe_preview_active",
            "source_verdict","source_patterns","sdk_importable","cli_on_path",
            "terminal_backend_cua","kvm_device_present","existing_space_verified",
            "original_production_admission","external_cua_calls"
        ) if k in cua})
        log("REVIEWED_ACTIVE",plugins=reviewed_caution)
        log("HELD_SAFETY",caution=sorted(n for n,v in held_report.items() if v["reason"]=="CAUTION"),
            version=sorted(n for n,v in held_report.items() if v["reason"]=="NEEDS_NEWER_HERMES"),
            dangerous=sorted(n for n,v in held_report.items() if v["reason"]=="DANGEROUS"),
            source_changed=sorted(n for n,v in held_report.items() if v["reason"]=="SOURCE_CHANGED"))
        log("COMPLETE",report_file="postflight/report.json",config_unchanged=True,source="verified_runtime")

if __name__=="__main__":
    try:main()
    except Exception as exc:log("HOLD",reason=type(exc).__name__)
