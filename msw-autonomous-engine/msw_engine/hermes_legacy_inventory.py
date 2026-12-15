"""Read-only inventory of every installed Hermes user plugin, including isolated Atlas profiles."""
import fcntl
import json
import os
import re
import subprocess
from collections import Counter
from pathlib import Path

BASE=Path("/var/data/msw-hermes")
HOME=BASE/"home"
ATLAS=BASE/"atlas-20261214-a2"
STATE=BASE/"msw-legacy-inventory-20261214-r1"
PY=BASE/"envs/v0.23.0-2bd378ed1b8d/bin/python"

def info(what, data):
    if not isinstance(data,str):
        data=json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(",",":"))
    print("MSWLEGACYINV",what,data[:6000],flush=True)

def realdir(p):
    return p.is_dir() and not p.is_symlink() and p.resolve()==p

def rows(profile):
    root=profile/"plugins"
    if not realdir(root): return []
    meta={}
    mp=root/".install-metadata.json"
    if mp.is_file() and not mp.is_symlink() and mp.stat().st_size<2000000:
        try: meta=json.loads(mp.read_text(encoding="utf-8-sig"))
        except (ValueError,OSError): pass
    out=[]
    for d in sorted(root.iterdir()):
        if not realdir(d) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}",d.name):
            continue
        manifest=next((x for x in (d/"plugin.yaml",d/"plugin.json") if x.is_file() and not x.is_symlink()),None)
        if manifest is None: continue
        rec=meta.get(d.name,{})
        if not isinstance(rec,dict): rec={}
        out.append({"name":d.name,"profile":profile.name,"manifest":manifest.name,
                    "pinned":rec.get("pinned") is True,"revision":str(rec.get("revision") or "")[:40],
                    "allow_removed":rec.get("allow_removed") is True})
    return out

def main():
    if os.getenv("RENDER_SERVICE_ID")!="srv-dbltdb9srm7s73ec0v00": return
    os.umask(0o077)
    if not realdir(BASE) or not realdir(HOME) or not PY.is_file():
        info("STOP","paths");return
    STATE.mkdir(mode=0o700,exist_ok=True)
    fd=os.open(STATE/"lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    fcntl.flock(fd,fcntl.LOCK_EX)
    script=("import json;from pathlib import Path;from hermes_yaml import safe_load;"
            "p=safe_load(Path('/var/data/msw-hermes/home/config.yaml').read_bytes())['plugins'];"
            "print(json.dumps({k:p.get(k,[]) for k in ('enabled','disabled','disabled_by_update')}))")
    env={"PATH":"/usr/local/bin:/usr/bin:/bin","HOME":str(HOME),"HERMES_HOME":str(HOME),"LANG":"C.UTF-8"}
    result=subprocess.run([str(PY),"-I","-B","-c",script],cwd=STATE,env=env,
                          stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=30)
    if result.returncode:
        info("STOP","config_parse");return
    config=json.loads(result.stdout)
    enabled=set(config.get("enabled") or [])
    disabled=set(config.get("disabled") or [])
    quarantine=set(config.get("disabled_by_update") or [])
    live=rows(HOME)
    main_names={x["name"] for x in live}
    profiles=ATLAS/"profiles"
    staged=[]
    by_profile={}
    if realdir(profiles):
        for p in sorted(profiles.iterdir()):
            if realdir(p):
                found=rows(p)
                by_profile[p.name]=len(found)
                staged.extend(found)
    receipt={}
    rr=ATLAS/"receipts.jsonl"
    if rr.is_file() and not rr.is_symlink():
        for line in rr.open(encoding="utf-8"):
            try: rec=json.loads(line)
            except ValueError: continue
            if isinstance(rec.get("plugin"),str):
                receipt[rec["plugin"]]={"status":rec.get("status"),"profile":rec.get("profile"),"source":rec.get("source")}
    for row in staged:
        row["receipt"]=receipt.get(row["name"],{}).get("status","UNRECORDED")
        row["already_live"]=row["name"] in main_names
    report={"schema":"msw.hermes.legacy-inventory.v1",
            "main_installed":len(main_names),"main_enabled":sorted(main_names&enabled),
            "main_disabled":sorted(main_names&disabled),"main_inactive":sorted(main_names-enabled-disabled),
            "main_names":sorted(main_names),"quarantined":sorted(quarantine),
            "atlas_profiles":by_profile,"atlas_items":staged,"atlas_receipts":len(receipt),
            "atlas_receipt_statuses":dict(Counter(v["status"] for v in receipt.values())),
            "staged_unmerged":len({x["name"] for x in staged if not x["already_live"]})}
    with (STATE/"results.json").open("w",encoding="utf-8") as f:
        json.dump(report,f,ensure_ascii=False,sort_keys=True)
    info("COUNTS",{k:report[k] for k in ("main_installed","staged_unmerged","atlas_profiles","atlas_receipts","atlas_receipt_statuses")})
    info("INACTIVE_MAIN",report["main_inactive"])
    info("STAGED_NAMES",sorted({x["name"] for x in staged if not x["already_live"]}))
    info("QUARANTINED",report["quarantined"])
    info("RECEIPT","OK")

if __name__=="__main__":
    try: main()
    except Exception as exc: info("ERROR",type(exc).__name__)

    # A direct, isolated startup invocation (unlike the child worker,
    # this script inherits the Render service identity).
    if os.getenv("RENDER_SERVICE_ID") == "srv-dbltdb9srm7s73ec0v00":
        try:
            from importlib.util import module_from_spec, spec_from_file_location
            source = Path(__file__).resolve().with_name("disk_housekeeping.py")
            if not source.is_file() or source.is_symlink():
                info("DISK_HOUSEKEEPING", "source_missing")
            else:
                spec = spec_from_file_location("msw_disk_housekeeping_once", source)
                if spec is None or spec.loader is None:
                    info("DISK_HOUSEKEEPING", "loader_missing")
                else:
                    module = module_from_spec(spec)
                    spec.loader.exec_module(module)
                    outcome = module.run_once()
                    info("DISK_HOUSEKEEPING", {
                        "state": outcome.get("state"),
                        "deleted_cache_files": outcome.get("deleted_cache_files", 0),
                        "available_delta_bytes": outcome.get("available_delta_bytes", 0),
                    })
        except Exception as exc:
            info("DISK_HOUSEKEEPING_ERROR", type(exc).__name__)

    # MSW disk housekeeping r2 — bounded archive audit and scratch cleanup
    if os.getenv("RENDER_SERVICE_ID") == "srv-dbltdb9srm7s73ec0v00":
        try:
            from importlib.util import module_from_spec, spec_from_file_location
            source2 = Path(__file__).resolve().with_name("disk_housekeeping_v2.py")
            if not source2.is_file() or source2.is_symlink():
                info("DISK_HOUSEKEEPING_V2", "source_missing")
            else:
                spec2 = spec_from_file_location("msw_disk_housekeeping_v2_once", source2)
                if spec2 is None or spec2.loader is None:
                    info("DISK_HOUSEKEEPING_V2", "loader_missing")
                else:
                    module2 = module_from_spec(spec2)
                    spec2.loader.exec_module(module2)
                    outcome2 = module2.run_once()
                    info("DISK_HOUSEKEEPING_V2", {
                        "state": outcome2.get("state"),
                        "deleted_files": outcome2.get("deleted_expired_scratch_or_verified_copies", 0),
                        "free_delta_bytes": outcome2.get("available_delta_bytes", 0),
                        "archive_duplicates_readonly": outcome2.get("redundant_archive_items_readonly", 0),
                    })
        except Exception as exc:
            info("DISK_HOUSEKEEPING_V2_ERROR", type(exc).__name__)

    # MSW release/staging footprint audit 20261214-r1
    if os.getenv("RENDER_SERVICE_ID") == "srv-dbltdb9srm7s73ec0v00":
        try:
            from importlib.util import module_from_spec, spec_from_file_location
            source3 = Path(__file__).resolve().with_name("disk_release_audit.py")
            if source3.is_file() and not source3.is_symlink():
                spec3 = spec_from_file_location("msw_disk_release_audit_once", source3)
                if spec3 and spec3.loader:
                    module3 = module_from_spec(spec3)
                    spec3.loader.exec_module(module3)
                    result3 = module3.audit()
                    info("DISK_RELEASE_AUDIT", {
                        "state": result3.get("state"),
                        "entries": result3.get("total_entries_scanned", 0),
                        "roots": list(result3.get("roots", {})),
                    })
        except Exception as exc:
            info("DISK_RELEASE_AUDIT_ERROR", type(exc).__name__)

    # MSW verified old-stage and cache hardlink dedup 20261214-r4
    if os.getenv("RENDER_SERVICE_ID") == "srv-dbltdb9srm7s73ec0v00":
        try:
            from importlib.util import module_from_spec, spec_from_file_location
            source4 = Path(__file__).resolve().with_name("disk_dedup_v4.py")
            if source4.is_file() and not source4.is_symlink():
                spec4 = spec_from_file_location("msw_disk_verified_dedup_once", source4)
                if spec4 and spec4.loader:
                    module4 = module_from_spec(spec4)
                    spec4.loader.exec_module(module4)
                    result4 = module4.run_once()
                    info("DISK_VERIFIED_DEDUP", {
                        "state": result4.get("state"),
                        "deleted_stage": result4.get("deleted_redundant_stage_files", 0),
                        "deleted_cache_links": result4.get("deleted_release_hardlink_copies_from_cache", 0),
                        "free_delta_bytes": result4.get("available_delta_bytes", 0),
                    })
        except Exception as exc:
            info("DISK_VERIFIED_DEDUP_ERROR", type(exc).__name__)

    # MSW safe cache hardlink cleanup 20261214-r5
    if os.getenv("RENDER_SERVICE_ID") == "srv-dbltdb9srm7s73ec0v00":
        try:
            from importlib.util import module_from_spec, spec_from_file_location
            source5 = Path(__file__).resolve().with_name("disk_cache_links_v5.py")
            if source5.is_file() and not source5.is_symlink():
                spec5 = spec_from_file_location("msw_cache_links_v5_once", source5)
                if spec5 and spec5.loader:
                    module5 = module_from_spec(spec5)
                    spec5.loader.exec_module(module5)
                    result5 = module5.run_once()
                    info("DISK_CACHE_LINKS_V5", {
                        "state": result5.get("state"),
                        "unlinked": result5.get("cache_hardlinks_unlinked", 0),
                        "free_delta_bytes": result5.get("available_delta_bytes", 0),
                        "active_home_scanned": result5.get("home_entries_scanned", 0),
                    })
        except Exception as exc:
            info("DISK_CACHE_LINKS_V5_ERROR", type(exc).__name__)

    # MSW signed-cache and per-file staging cleanup r6
    if os.getenv("RENDER_SERVICE_ID") == "srv-dbltdb9srm7s73ec0v00":
        try:
            from importlib.util import module_from_spec, spec_from_file_location
            source6 = Path(__file__).resolve().with_name("disk_cleanup_r6.py")
            if source6.is_file() and not source6.is_symlink():
                spec6 = spec_from_file_location("msw_disk_cleanup_r6_once", source6)
                if spec6 and spec6.loader:
                    module6 = module_from_spec(spec6)
                    spec6.loader.exec_module(module6)
                    outcome6 = module6.run_once()
                    info("DISK_CLEANUP_R6", {
                        "state": outcome6.get("state"),
                        "removed_files": outcome6.get("files_removed", 0),
                        "free_delta_bytes": outcome6.get("available_delta_bytes", 0),
                        "cache": outcome6.get("cache", {}).get("state"),
                        "stage": outcome6.get("stage", {}).get("state"),
                    })
        except Exception as exc:
            info("DISK_CLEANUP_R6_ERROR", type(exc).__name__)

    # MSW PR63: additive Polish metadata router; the inventory hook already runs
    # in the background. Failed installation must not stop the pinned supervisor.
    if os.getenv("RENDER_SERVICE_ID") == "srv-dbltdb9srm7s73ec0v00":
        try:
            import sys
            installer = Path(__file__).resolve().with_name("router_pr63") / "install_router_pr63.py"
            if installer.is_file() and installer.resolve() == installer:
                proc = subprocess.run(
                    [sys.executable, "-I", "-B", "-u", str(installer)],
                    stdin=subprocess.DEVNULL, timeout=600, check=False,
                )
                info("PR63_NATIVE_INSTALL", {"returncode": proc.returncode})
            else:
                info("PR63_NATIVE_INSTALL", {"state": "HOLD", "reason": "missing_source"})
        except Exception as exc:
            info("PR63_NATIVE_INSTALL", {"state": "HOLD", "reason": type(exc).__name__})
