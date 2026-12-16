"""Pre-cutover rehearsal of the existing private session database.

Resume only on the previously verified archive. Both readers use the same
disposable copy in sequence. Never open the live DB, dispatch
jobs, change source/profile pins, replace a live DB, or launch a second owner.
"""
import ast
from contextlib import closing
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import subprocess
import tempfile
import time

SERVICE="srv-dbltdb9srm7s73ec0v00"
BASE=Path("/var/data/msw-hermes")
HOME=BASE/"home"
STATE=BASE/"upgrade-0.23.4-8fc037444731-r1"
NEW=STATE/"release"
NEWPY=STATE/"env/bin/python"
OLD=BASE/"releases/v0.23.0-2bd378ed1b8d"
OLDPY=BASE/"envs/v0.23.0-2bd378ed1b8d/bin/python"
V46=BASE/"deployments/bridge-v46-supplement-ack-reconciliation-20261118"
DEST=STATE/"cutover-preflight-r1"
TARGET="8fc0374447313e276f6b9a2764bfc750190c966a"
MANIFEST="startup/chatgpt-primary-pins.json"
LAUNCHER="startup/launch_chatgpt_primary.py"
PROFILE="python/msw_engine/blocked_supplement_sources.json"
ADAPTER="python/native_session_adapter.py"
PINNED={MANIFEST:"581606ed491508cd72cca6f5277865d058f5693f2028c19fef9f0534ac1c1db6",
        LAUNCHER:"84d65551082efc82b983f7d0c31c8fe1b864ea1f3e77e49cb138a00326adf62e",
        PROFILE:"b1675ca2305a4e7f97b7a92a930a5ab6e03c6a37afa1aab955c6c500917b799f",
        ADAPTER:"b2791c61bec9a5d3c47ff3048a450833422fd48d91b9c0b41dee1671f20d82fe"}
NEW_ADAPTER="046150a7a9eff3e3559bc9cb407acfc41c18f477b5b00f360bc38f8eb558d68f"
MAX_DB=250_000_000
RESERVE=1_300_000_000
SLACK=32_000_000
# Existing BACKUP_VERIFIED event: archive bytes, messages and sessions.
# The prior run did not emit a digest. Check identity across this run only.
REVIEWED=(233820160,11453,3061)

def need(ok,code):
    if not ok: raise ValueError(code)

def note(event,**fields):
    print("MSWHERMES0234CUTOVER",event,json.dumps(fields,sort_keys=True,ensure_ascii=True),flush=True)

def safe_dir(p):
    s=p.lstat()
    need(p.resolve()==p and stat.S_ISDIR(s.st_mode) and s.st_uid==os.geteuid() and not s.st_mode&0o022,"directory")
    return p

def file_info(p,limit):
    s=p.lstat()
    need(p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==os.geteuid() and s.st_nlink==1
         and not s.st_mode&0o022 and s.st_size<=limit,"file")
    return s

def read(p,limit=4_000_000):
    s=file_info(p,limit)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        current=os.fstat(f.fileno())
        need((s.st_dev,s.st_ino)==(current.st_dev,current.st_ino),"file_identity")
        raw=f.read(limit+1)
        need(len(raw)==current.st_size,"file_read")
        return raw

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def file_sha(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
    return h.hexdigest()

def readonly(p,immutable=False):
    uri=p.as_uri()+"?mode=ro"+("&immutable=1" if immutable else "")
    db=sqlite3.connect(uri,uri=True,timeout=4)
    db.execute("PRAGMA query_only=ON")
    return db

def room(required):
    need(shutil.disk_usage(BASE).free>=RESERVE+required,"disk_reserve")

def working_copy(source,target):
    info=file_info(source,MAX_DB)
    need(not os.path.lexists(target),"backup_exists")
    started=time.monotonic()
    with closing(readonly(source,immutable=True)) as src:
        n=src.execute("PRAGMA page_count").fetchone()[0]*src.execute("PRAGMA page_size").fetchone()[0]
        need(0<n==info.st_size<=MAX_DB,"database_size")
        # One copy plus space for a full journal or WAL during the probes.
        room(n+MAX_DB+SLACK)
        def progress(status,remaining,total):
            need(time.monotonic()-started<55,"backup_deadline")
            need(total*src_page<=MAX_DB,"backup_size")
            room(remaining*src_page+MAX_DB+SLACK)
        src_page=src.execute("PRAGMA page_size").fetchone()[0]
        with closing(sqlite3.connect(str(target),timeout=4)) as dst:
            src.backup(dst,pages=256,progress=progress,sleep=.05)
            need(dst.execute("PRAGMA integrity_check").fetchone()==("ok",),"backup_integrity")
    need(file_info(target,MAX_DB).st_size>0,"backup_empty")
    with target.open("rb") as f:os.fsync(f.fileno())

def fingerprint(path,immutable=False):
    with closing(readonly(path,immutable)) as db:
        need(db.execute("PRAGMA integrity_check").fetchone()==("ok",),"database_integrity")
        cols={r[1] for r in db.execute("PRAGMA table_info(messages)")}
        wanted=("id","session_id","role","content","tool_calls","timestamp","active","finish_reason")
        need(set(wanted)<=cols,"message_schema")
        h=hashlib.sha256();n=0
        for row in db.execute("SELECT "+",".join(wanted)+" FROM messages ORDER BY id"):
            wire=json.dumps(row,ensure_ascii=True,separators=(",",":"),default=lambda v:{"bytes_sha":sha(v)} if isinstance(v,bytes) else str(v))
            h.update(wire.encode());h.update(b"\n");n+=1
            need(n<=2_000_000,"message_count_limit")
        sessions=db.execute("SELECT count(*) FROM sessions").fetchone()[0]
        return {"messages":n,"sessions":sessions,"messages_sha256":h.hexdigest()}

def verified_archive(saved):
    info=file_info(saved,MAX_DB)
    need(info.st_size==REVIEWED[0] and not info.st_mode&0o077,"unreviewed_archive")
    # immutable=1 must not hide a pending transaction or touch sidecar files.
    for suffix in ("-wal","-journal"):
        sidecar=Path(str(saved)+suffix)
        if os.path.lexists(sidecar):file_info(sidecar,0)
    digest=file_sha(saved)
    before=fingerprint(saved,immutable=True)
    need((before["messages"],before["sessions"])==REVIEWED[1:],"archive_counts")
    return before,digest

PROBE=r'''import inspect,json,os,sqlite3,sys,sysconfig
from pathlib import Path
from urllib.parse import urlsplit,unquote
src=Path(sys.argv[1]);root=Path(sys.argv[2]);dbpath=root/"state.db"
sys.path.insert(0,str(src))
protected=Path("/var/data/msw-hermes/home")
allowed=tuple(Path(sysconfig.get_path(k)).resolve() for k in ("stdlib","platstdlib","purelib","platlib") if sysconfig.get_path(k))
def audit(event,args):
    if event in ("socket.connect","socket.sendto","socket.getaddrinfo","os.system","subprocess.Popen","os.exec","os.posix_spawn","os.fork"):
        raise PermissionError("offline")
    if event=="sqlite3.connect":
        value=str(args[0])
        if value!=":memory:":
            p=Path(unquote(urlsplit(value).path) if value.startswith("file:") else value).resolve()
            if not p.is_relative_to(root):raise PermissionError("copy_only")
    if event=="open" and args and isinstance(args[0],str):
        p=Path(args[0]).resolve()
        flags=args[2] if len(args)>2 and isinstance(args[2],int) else 0
        mode=args[1] if len(args)>1 else None
        writing=mode not in (None,"r","rb") or flags&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND)
        if writing and not p.is_relative_to(root):
            raise PermissionError("copy_write_only")
        if p==protected or p.is_relative_to(protected):
            if not (not writing and p.suffix in (".py",".pyc",".so",".pyi",".pth") and
                any(p.is_relative_to(q) for q in allowed if q.is_relative_to(protected/"tools"))):
                raise PermissionError("production_home")
sys.addaudithook(audit)
phase="imports"
try:
    from hermes_state_registry import acquire,release_or_close
    phase="select_session"
    with sqlite3.connect(dbpath.as_uri()+"?mode=ro",uri=True) as c:
        row=c.execute("SELECT id FROM sessions ORDER BY id LIMIT 1").fetchone()
    phase="runtime_open"
    db=acquire(dbpath)
    try:
        phase="native_read"
        if row is not None:
            rows=db.get_messages(row[0])
            assert isinstance(rows,list)
    finally:release_or_close(db)
    phase="integrity"
    with sqlite3.connect(dbpath.as_uri()+"?mode=ro",uri=True) as c:
        assert c.execute("PRAGMA integrity_check").fetchone()==("ok",)
    print("CUTOVER_COPY_OK",flush=True)
except BaseException as e:
    print("CUTOVER_COPY_HOLD "+json.dumps({"phase":phase,"type":type(e).__name__}),flush=True)
    raise SystemExit(1)
'''

def probe(python,release,root,label):
    env={"PATH":str(python.parent)+":/usr/local/bin:/usr/bin:/bin","HOME":str(root),"HERMES_HOME":str(root),
         "TMPDIR":str(root),"LANG":"C.UTF-8","PYTHONNOUSERSITE":"1","PYTHONDONTWRITEBYTECODE":"1","HERMES_ENABLE_PROJECT_PLUGINS":"0"}
    room(MAX_DB+SLACK)
    with subprocess.Popen([str(python),"-I","-B","-u","-c",PROBE,str(release),str(root)],
            cwd=root,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT) as p:
        deadline=time.monotonic()+75
        try:
            while True:
                room(SLACK)
                need(time.monotonic()<deadline,"probe_deadline")
                try:
                    output,_=p.communicate(timeout=.2)
                    break
                except subprocess.TimeoutExpired:pass
        except BaseException:
            p.kill()
            p.wait()
            raise
    room(SLACK)
    lines=output.decode("utf-8","replace").splitlines()
    ok=p.returncode==0 and "CUTOVER_COPY_OK" in lines
    if not ok:
        details=[json.loads(l.split(" ",1)[1]) for l in lines if l.startswith("CUTOVER_COPY_HOLD ")]
        note("HOLD_COPY",step=label,details=details[-1:] or [{"type":"unknown"}])
    return ok

def rehearse(saved):
    room(SLACK)
    before,backup_sha=verified_archive(saved)
    note("ARCHIVE_RECHECKED",database_bytes=saved.stat().st_size,sessions=before["sessions"],
         messages=before["messages"],live_database_write=False)
    with tempfile.TemporaryDirectory(prefix="forward-",dir=DEST) as td:
        root=Path(td)
        db=root/"state.db"
        working_copy(saved,db)
        need(fingerprint(db)==before,"copy_identity_changed")
        # Read the actual migrated database with the old runtime, preserving
        # its journal state. Neither runtime receives a path to the archive.
        need(probe(NEWPY,NEW,root,"forward_0234"),"new_copy_failed")
        file_info(db,MAX_DB)
        need(fingerprint(db)==before,"historical_message_identity_changed")
        need(probe(OLDPY,OLD,root,"old_reader_after_upgrade"),"rollback_reader_failed")
        file_info(db,MAX_DB)
        need(fingerprint(db)==before,"rollback_message_identity_changed")
    room(SLACK)
    need(verified_archive(saved)==(before,backup_sha),"backup_changed")
    return before,backup_sha

def main():
    need(os.getenv("RENDER_SERVICE_ID")==SERVICE,"service")
    os.umask(0o077)
    for p in (BASE,HOME,STATE,V46,NEW,OLD):safe_dir(p)
    candidate=json.loads(read(STATE/"receipt.json",100000))
    adapters=json.loads(read(STATE/"adapter-stage-r1/receipt.json",100000))
    need(candidate.get("revision")==TARGET and candidate.get("state")=="candidate_ready" and
         candidate.get("proof",{}).get("plugin_manifests_checked")==111 and
         candidate.get("proof",{}).get("manifest_issue_count")==0,"candidate")
    active=[r for r in adapters.get("candidates",[]) if r.get("release")==V46.name]
    need(len(active)==1 and active[0].get("new_adapter_sha256")==NEW_ADAPTER and
         active[0].get("api_compatible") is True,"active_adapter")
    for p,pin in PINNED.items():need(sha(read(V46/p))==pin,"production_pin")
    manifest=json.loads(read(V46/MANIFEST))
    files=manifest["files"]
    need(len(files)==117,"production_manifest_count")
    for name,pin in files.items():
        rel=Path(name)
        need(not rel.is_absolute() and ".." not in rel.parts and sha(read(V46/rel))==pin,"production_manifest_file")
    profile=json.loads(read(V46/PROFILE))
    need(profile["files"]["native_session_adapter.py"]==PINNED[ADAPTER],"historical_profile_pin")
    adapter=read(STATE/"adapter-stage-r1"/(V46.name+".native_session_adapter.py"))
    need(sha(adapter)==NEW_ADAPTER,"candidate_adapter_pin")
    for p in (OLDPY,NEWPY):need(p.is_file(),"interpreter")
    DEST.mkdir(mode=0o700,exist_ok=True);safe_dir(DEST)
    with os.fdopen(os.open(DEST/"lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600),"w") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        result=DEST/"receipt.json"; saved=DEST/"state-before.sqlite"
        if result.exists():return note("DONE",**json.loads(read(result,100000)))
        if not os.path.lexists(saved):return note("HOLD",reason="reviewed_archive_missing")
        before,backup_sha=rehearse(saved)
        # The old adapter's receipt includes the original runtime identity. A
        # source-only replacement cannot preserve receipts by changing PINS.
        # The existing historical profile stays pinned; do not rewrite it.
        report={"state":"database_rehearsal_passed","new_runtime_copy":True,"old_reader_copy":True,
                "existing_messages_unchanged":True,"sessions":before["sessions"],"messages":before["messages"],
                "backup_sha256":backup_sha,"backup_bytes":saved.stat().st_size,
                "production_manifest_verified":len(files),"historical_receipt_profile_preserved":True,
                "production_engine_switched":False,"production_database_modified":False,"provider_calls":0,
                "remaining_gate":"version-bound receipt readback and reviewed V46 successor startup"}
        with result.open("x") as f:json.dump(report,f,sort_keys=True);f.flush();os.fsync(f.fileno())
        note("RESULT",**report)

if __name__=="__main__":
    try:main()
    except Exception as exc:
        reason=str(exc) if type(exc) is ValueError and re.fullmatch(r"[a-zA-Z_]{1,90}",str(exc)) else type(exc).__name__
        note("STOP",reason=reason)
