"""Stage an existing MSW native-session adapter for Hermes 0.23.4.

Only verified historical deployment artifacts are examined. No live launch,
database, configuration, provider, queue or authorization changes. The
candidate keeps the complete adapter logic and changes only three runtime
identity constants. Activation requires a separately verified active pin chain.
"""
import ast
import fcntl
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

BASE = Path("/var/data/msw-hermes")
OLD = BASE / "releases/v0.23.0-2bd378ed1b8d"
OLDPY = BASE / "envs/v0.23.0-2bd378ed1b8d/bin/python"
STATE = BASE / "upgrade-0.23.4-8fc037444731-r1"
NEW = STATE / "release"
NEWPY = STATE / "env/bin/python"
DEST = STATE / "adapter-stage-r1"
SUP = BASE / "github-supplement-transport/releases/v3-20261118/supplement_supervisor.py"
SUP_PIN = "c5c33b8694a50eb873d0d59f7519e6f34b27ed686ca8df6a3d62f67bb818dd02"
SERVICE = "srv-dbltdb9srm7s73ec0v00"
TARGET = "8fc0374447313e276f6b9a2764bfc750190c966a"
MANIFEST = "startup/chatgpt-primary-pins.json"
LAUNCHER = "startup/launch_chatgpt_primary.py"
ADAPTER = "python/native_session_adapter.py"
TOP = "bridge-top-level-pins.json"
KEYS = {"RELEASE", "PYTHON", "PINS"}
NAME = re.compile(r"^[a-zA-Z0-9_.-]{1,110}$")

def need(ok, reason):
    if not ok:
        raise ValueError(reason)

def note(event, **data):
    print("MSWHERMES0234ADAPTER", event, json.dumps(data, sort_keys=True, ensure_ascii=True), flush=True)

def safe_dir(p):
    s = p.lstat()
    need(p.resolve() == p and stat.S_ISDIR(s.st_mode) and s.st_uid == os.geteuid()
         and not s.st_mode & 0o022, "directory")
    return p

def read(p, limit=4000000):
    need(p.resolve() == p, "path")
    fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as f:
        s = os.fstat(f.fileno())
        need(stat.S_ISREG(s.st_mode) and s.st_uid == os.geteuid()
             and not s.st_mode & 0o022 and s.st_nlink == 1 and s.st_size <= limit, "file")
        raw = f.read(limit + 1)
        need(len(raw) == s.st_size, "read")
        return raw

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def blob(raw):
    return hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()

def assignment(tree, name):
    found = [n for n in tree.body if isinstance(n, ast.Assign) and len(n.targets) == 1
             and isinstance(n.targets[0], ast.Name) and n.targets[0].id == name]
    need(len(found) == 1, "assignment_" + name)
    return found[0]

def path_value(node):
    need(isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
         and node.func.id == "Path" and len(node.args) == 1 and not node.keywords, "path_assignment")
    return ast.literal_eval(node.args[0])

def remainder(tree):
    return ast.dump(ast.Module(body=[n for n in tree.body if not (
        isinstance(n, ast.Assign) and len(n.targets) == 1 and
        isinstance(n.targets[0], ast.Name) and n.targets[0].id in KEYS)],
        type_ignores=tree.type_ignores), include_attributes=False)

def adapt(raw, source_pins):
    text = raw.decode("utf-8")
    tree = ast.parse(text)
    rel, py, pins = (assignment(tree, name) for name in ("RELEASE", "PYTHON", "PINS"))
    need(path_value(rel.value) == str(OLD) and path_value(py.value) == str(OLDPY), "old_runtime")
    before = ast.literal_eval(pins.value)
    need(isinstance(before, dict) and 4 <= len(before) <= 12 and
         {"run_agent.py", "hermes_state_registry.py", "hermes_state.py", "hermes_cli/config.py"} <= set(before), "old_pins")
    after = {}
    for key, expected in before.items():
        need(key in source_pins and isinstance(expected, str) and re.fullmatch(r"[0-9a-f]{64}", expected), "source_pin_shape")
        need(sha(read(OLD / key)) == expected, "old_source_pin")
        candidate = read(NEW / key)
        need(blob(candidate) == source_pins[key], "candidate_source_pin")
        after[key] = sha(candidate)
    lines = text.splitlines(keepends=True)
    changes = [(rel, "RELEASE = Path(" + repr(str(NEW)) + ")\n"),
               (py, "PYTHON = Path(" + repr(str(NEWPY)) + ")\n"),
               (pins, "PINS = " + repr(after) + "\n")]
    for node, replacement in sorted(changes, key=lambda pair: pair[0].lineno, reverse=True):
        need(node.col_offset == 0, "assignment_layout")
        lines[node.lineno - 1:node.end_lineno] = [replacement]
    result = "".join(lines)
    next_tree = ast.parse(result)
    need(remainder(tree) == remainder(next_tree), "adapter_logic_changed")
    compile(result, "native_session_adapter.py", "exec")
    kwargs = set()
    run_kwargs = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name) and node.func.id == "AIAgent":
            need(all(x.arg is not None for x in node.keywords), "dynamic_agent_arguments")
            kwargs.update(x.arg for x in node.keywords)
        if isinstance(node.func, ast.Attribute) and node.func.attr == "run_conversation":
            need(all(x.arg is not None for x in node.keywords), "dynamic_run_arguments")
            run_kwargs.update(x.arg for x in node.keywords)
    need({"session_id", "session_db", "enabled_toolsets", "provider", "model"} <= kwargs, "agent_contract")
    return result.encode(), sorted(kwargs), sorted(run_kwargs)

def candidate_contract(agent_args, run_args):
    probe = r'''import inspect,json,os,sys,sysconfig
from pathlib import Path
src=Path(sys.argv[1]); root=Path(sys.argv[2])
sys.path.insert(0,str(src))
protected=Path("/var/data/msw-hermes/home")
allowed=tuple(Path(sysconfig.get_path(k)).resolve() for k in ("stdlib","platstdlib","purelib","platlib") if sysconfig.get_path(k))
def audit(event,args):
    if event in ("socket.connect","socket.sendto","socket.getaddrinfo","os.system","os.exec","os.posix_spawn","os.fork","subprocess.Popen"):
        raise PermissionError("offline")
    if event=="sqlite3.connect" and str(args[0])!=":memory:" and str(root) not in str(args[0]):
        raise PermissionError("synthetic_db_only")
    if event=="open" and args and isinstance(args[0],str):
        p=Path(args[0])
        if p.is_absolute():
            p=p.resolve()
            if p==protected or p.is_relative_to(protected):
                flags=args[2] if len(args)>2 and isinstance(args[2],int) else 0
                mode=args[1] if len(args)>1 else None
                if not (mode in (None,"r","rb") and not flags&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND)
                    and p.suffix in (".py",".pyc",".so",".pyi",".pth")
                    and any(p.is_relative_to(q) for q in allowed if q.is_relative_to(protected/"tools"))):
                    raise PermissionError("production_home")
from hermes_cli.version_info import get_version_info
info=get_version_info()
assert info.base_version=="0.23.4" and info.commit=="8fc0374447313e276f6b9a2764bfc750190c966a"
sys.addaudithook(audit)
try:
    from run_agent import AIAgent
    a,r=json.loads(sys.argv[3])
    missing=sorted(set(a)-set(inspect.signature(AIAgent).parameters))
    missing_run=sorted(set(r)-set(inspect.signature(AIAgent.run_conversation).parameters))
    print("ADAPTER_CONTRACT "+json.dumps({"missing":missing,"missing_run":missing_run}),flush=True)
except Exception as exc:
    print("ADAPTER_CONTRACT_ERROR "+type(exc).__name__,flush=True)
    raise SystemExit(1)
'''
    with tempfile.TemporaryDirectory(dir=DEST) as td:
        env={"PATH":str(NEWPY.parent)+":/usr/local/bin:/usr/bin:/bin","HOME":td,"HERMES_HOME":td,
             "TMPDIR":td,"LANG":"C.UTF-8","PYTHONNOUSERSITE":"1","PYTHONDONTWRITEBYTECODE":"1",
             "HERMES_ENABLE_PROJECT_PLUGINS":"0","GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null"}
        p=subprocess.run([str(NEWPY),"-I","-B","-u","-c",probe,str(NEW),td,json.dumps([agent_args,run_args])],
            cwd=NEW,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=70)
        lines=p.stdout.decode("utf-8","replace").splitlines()
        records=[json.loads(l.split(" ",1)[1]) for l in lines if l.startswith("ADAPTER_CONTRACT ")]
        if p.returncode or len(records)!=1:
            return {"error":"offline_contract_failed","returncode":p.returncode}
        return records[0]

def main():
    need(os.getenv("RENDER_SERVICE_ID")==SERVICE,"service")
    os.umask(0o077)
    safe_dir(BASE); safe_dir(STATE); safe_dir(NEW)
    receipt=json.loads(read(STATE/"receipt.json",100000))
    proof=receipt.get("proof",{})
    need(receipt.get("revision")==TARGET and receipt.get("state")=="candidate_ready"
         and proof.get("synthetic_db_migration") is True and proof.get("manifest_issue_count")==0
         and receipt.get("engine_switched") is False and NEWPY.is_file(), "candidate_not_ready")
    need(sha(read(SUP,1000001))==SUP_PIN,"supervisor_pin")
    supertree=ast.parse(read(SUP,1000001))
    literals={n.value for n in ast.walk(supertree) if isinstance(n,ast.Constant) and isinstance(n.value,str) and len(n.value)<350}
    roots=safe_dir(BASE/"deployments")
    dirs=sorted(p for p in roots.iterdir() if NAME.fullmatch(p.name) and p.is_dir() and not p.is_symlink())
    need(len(dirs)<=80,"deployment_limit")
    DEST.mkdir(mode=0o700,exist_ok=True); safe_dir(DEST)
    with os.fdopen(os.open(DEST/"lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600),"w") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        report_path=DEST/"receipt.json"
        if report_path.exists():
            return note("DONE",**json.loads(read(report_path,100000)))
        found=[]; contracts={}
        for folder in dirs:
            if not all((folder/n).is_file() for n in (MANIFEST,LAUNCHER,ADAPTER,TOP)):
                continue
            try:
                safe_dir(folder)
                manifest_raw=read(folder/MANIFEST)
                manifest=json.loads(manifest_raw)
                launch=read(folder/LAUNCHER)
                launch_tree=ast.parse(launch)
                need(ast.literal_eval(assignment(launch_tree,"MANIFEST_SHA256").value)==sha(manifest_raw),"launcher_manifest_pin")
                need(path_value(assignment(launch_tree,"RELEASE").value)==str(folder),"launcher_release")
                files=manifest["files"]
                original=read(folder/ADAPTER); top_raw=read(folder/TOP)
                need(files[ADAPTER]==sha(original) and files[TOP]==sha(top_raw),"manifest_adapter_pin")
                need(json.loads(top_raw)["files"]["native_session_adapter.py"]==sha(original),"top_adapter_pin")
                updated, agent_args, run_args=adapt(original,receipt["source_pins"])
                key=(tuple(agent_args),tuple(run_args))
                if key not in contracts:
                    need(len(contracts)<5,"contract_limit")
                    contracts[key]=candidate_contract(agent_args,run_args)
                contract=contracts[key]
                need(contract.get("missing")==[] and contract.get("missing_run")==[],"candidate_adapter_api")
                dest=DEST/(folder.name+".native_session_adapter.py")
                if dest.exists():
                    need(read(dest)==updated,"candidate_drift")
                else:
                    with dest.open("xb") as f: f.write(updated)
                active_ref=any(folder.name==s or str(folder)==s or str(folder)+"/"+LAUNCHER==s for s in literals)
                row={"release":folder.name,"old_adapter_sha256":sha(original),"new_adapter_sha256":sha(updated),
                     "launcher_sha256":sha(launch),"manifest_sha256":sha(manifest_raw),
                     "supervisor_literal_reference":active_ref,"api_compatible":True,"guard_logic_unchanged":True}
                found.append(row)
                note("STAGED",**row)
            except (ValueError,KeyError,TypeError,OSError,TimeoutError,subprocess.TimeoutExpired) as exc:
                reason=str(exc) if type(exc) is ValueError and re.fullmatch(r"[a-zA-Z_]{1,90}",str(exc)) else type(exc).__name__
                note("HOLD_RELEASE",release=folder.name,reason=reason)
        references=sorted(d.name for d in dirs if any(d.name==s or str(d)==s or str(d)+"/"+LAUNCHER==s for s in literals))
        report={"state":"adapter_staged" if found else "adapter_hold","staged_count":len(found),
                "supervisor_verified":True,"supervisor_literal_references":references,"candidates":found,
                "production_engine_switched":False,"production_db_modified":False,"provider_calls":0,
                "required_cutover":"verify actual active launcher and complete pin chain, backup/restore, then explicit cutover"}
        with report_path.open("x") as f:json.dump(report,f,sort_keys=True)
        note("RESULT",**report)

if __name__=="__main__":
    try: main()
    except Exception as exc:
        reason=str(exc) if type(exc) is ValueError and re.fullmatch(r"[a-zA-Z_]{1,90}",str(exc)) else type(exc).__name__
        note("STOP",reason=reason)
