"""Side-by-side Hermes 0.23.4 installation on the existing MSW worker.

Pinned official commit and lock, separate source, dependencies and synthetic
profile. No production config/DB writes, old-runtime replacement, provider
requests, new Render resources, or automatic cutover. Fail closed on tests.
"""
import ast, fcntl, hashlib, json, os, re, shutil, signal, stat, subprocess, sys, tempfile, time, tomllib
from pathlib import Path
import platform,ssl,tarfile
from urllib.parse import urlsplit
from urllib.request import build_opener,HTTPSHandler,ProxyHandler,HTTPRedirectHandler,Request
BASE=Path("/var/data/msw-hermes")
LIVE=BASE/"home"
OLD=BASE/"releases/v0.23.0-2bd378ed1b8d"
OLDPY=BASE/"envs/v0.23.0-2bd378ed1b8d/bin/python"
STATE=BASE/"upgrade-0.23.4-8fc037444731-r1"
RELEASE=STATE/"release"
ENV=STATE/"env"
FIXTURE=STATE/"fixture-home"
SERVICE="srv-dbltdb9srm7s73ec0v00"
TARGET="8fc0374447313e276f6b9a2764bfc750190c966a"
TAG="v0.23.4"
TREE="cd90ec2cf34d1d901f7a8e8233fd382f31249bdc"
URL="https://github.com/NousResearch/hermes-agent.git"
RESERVE=1300000000
PINS={
"pm/lock.json":"1f6326924cbbfd3ddbd06bc7b2b01b4c26ecb7f0",
"pyproject.toml":"5bd59c9bc50c976e25c8fa879f90e04480d6d346",
"uv.lock":"5dd66348e57e0754ee870498e00737f10576667d",
"run_agent.py":"d0c4d9330c057d6c6ff679cf8c4b06bb92aceae6",
"hermes_state_registry.py":"5abfed8094a36ddbe574c1bc8a154b196e03a390",
"hermes_state.py":"aed8cea8d97fe190918aac3428d5e75c58087935",
"hermes_cli/config.py":"021e615af30eeee33a548401c0fbea5d9c1769c1",
"hermes_cli/plugins.py":"8dfe4b6d3d70d26a5af3f7d83a3b97fcae136fca",
"hermes_cli/plugins_manifest.py":"22ecbc213b62c869847f60d34f586204d2c98fdf",
"hermes_cli/version_info.py":"d2f437147253be5daa3b35a9949ceb603abbcba9",
}
OLD_FIXTURE=r'''import json,sys,sqlite3
from pathlib import Path
src=Path(sys.argv[1]);root=Path(sys.argv[2])
sys.path.insert(0,str(src))
from hermes_state_registry import acquire,release_or_close
db=acquire(root/"state.db")
try:
    db.create_session("msw-upgrade-synthetic","cli")
    db.append_message("msw-upgrade-synthetic","user","MSW synthetic migration fixture")
    db.append_message("msw-upgrade-synthetic","assistant","MSW fixture response",finish_reason="stop")
    rows=db.get_messages("msw-upgrade-synthetic")
    assert len(rows)==2
finally:release_or_close(db)
print("MSW_UPGRADE_OLD_FIXTURE_OK")
'''
NEW_FIXTURE=r'''import json,sys,inspect,sqlite3,os
from pathlib import Path
src=Path(sys.argv[1]);root=Path(sys.argv[2])
sys.path.insert(0,str(src))
phase="start"
# Resolve interpreter-library paths before adding the audit hook. Importing
# sysconfig from inside an open-event callback can recursively reenter it
# while the module is only partially initialized.
import sysconfig
protected=Path("/var/data/msw-hermes/home")
allowed=tuple(Path(sysconfig.get_path(k)).resolve() for k in ("stdlib","platstdlib","purelib","platlib") if sysconfig.get_path(k))
def stop(event,args):
    if event in ("socket.connect","socket.sendto","socket.getaddrinfo","os.system","os.exec","os.posix_spawn","os.fork"):
        raise PermissionError("offline_fixture")
    if event=="sqlite3.connect":
        target=str(args[0])
        if target!=":memory:" and str(root) not in target:
            raise PermissionError("only_synthetic_database")
    if event=="open" and args and isinstance(args[0],str):
        path=Path(args[0])
        if path.is_absolute():
            p=path.resolve()
            if p==protected or p.is_relative_to(protected):
                # Interpreter libraries can live inside the managed home.
                # All config, DB, credentials and plugin data remain blocked.
                flags=args[2] if len(args)>2 and isinstance(args[2],int) else 0
                mode=args[1] if len(args)>1 else None
                if not (mode in (None,"r","rb") and not flags&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND)
                    and p.suffix in (".py",".pyc",".so",".pyi",".pth")
                    and any(p.is_relative_to(q) for q in allowed if q.is_relative_to(protected/"tools"))):
                    raise PermissionError("production_home")
# Version discovery needs git, so resolve exact official release identity first.
from hermes_cli.version_info import get_version_info
info=get_version_info()
assert info.base_version=="0.23.4" and info.commit=="8fc0374447313e276f6b9a2764bfc750190c966a"
sys.addaudithook(stop)
try:
    phase="native_import_manifest"
    from hermes_cli.plugins_manifest import version_satisfies
    phase="native_import_plugins"
    from hermes_cli.plugins import VALID_HOOKS
    phase="native_import_config"
    from hermes_cli.config import load_config,get_env_value
    phase="native_import_state"
    from hermes_state_registry import acquire,release_or_close
    phase="native_import_agent"
    from run_agent import AIAgent
    phase="native_import_mcp"
    import mcp
    phase="native_import_fastapi"
    import fastapi
    phase="adapter_contract"
    parameters=set(inspect.signature(AIAgent).parameters)
    needed={"model","provider","base_url","skip_context_files","skip_memory","skip_background_review","load_soul_identity","run_budget_seconds","cwd"}
    assert needed.issubset(parameters)
    assert callable(getattr(AIAgent,"run_conversation",None))
    phase="synthetic_database_migration"
    db=acquire(root/"state.db")
    try:
        before=db.get_messages("msw-upgrade-synthetic")
        assert len(before)==2
        assert before[0]["content"]=="MSW synthetic migration fixture"
        assert before[1]["content"]=="MSW fixture response"
        db.append_message("msw-upgrade-synthetic","user","MSW migrated fixture")
        after=db.get_messages("msw-upgrade-synthetic")
        assert len(after)==3 and after[-1]["content"]=="MSW migrated fixture"
    finally:release_or_close(db)
    with sqlite3.connect((root/"state.db").as_uri()+"?mode=ro",uri=True) as con:
        assert con.execute("PRAGMA integrity_check").fetchone()[0]=="ok"
        cols={x[1] for x in con.execute("PRAGMA table_info(messages)")}
        assert {"id","session_id","role","content","tool_calls","timestamp","active","finish_reason"}.issubset(cols)
    phase="plugin_manifest_compatibility"
    entries=json.loads((root/"plugin-manifest-checks.json").read_text())
    issues=[]
    for p in entries:
        spec=p["requires_hermes"]
        if spec and not version_satisfies(spec,"0.23.4"):issues.append({"name":p["name"],"reason":"version"})
        unknown=sorted(set(p["hooks"])-set(VALID_HOOKS))
        if unknown:issues.append({"name":p["name"],"reason":"unknown_hooks","hooks":unknown[:10]})
    result=dict(version=info.base_version,commit=info.commit,synthetic_db_migration=True,adapter_contract=True,plugin_manifests_checked=len(entries),manifest_issues=issues[:30],manifest_issue_count=len(issues),provider_calls=0,live_db_modified=False)
    print("MSW_UPGRADE_NEW_FIXTURE "+json.dumps(result,sort_keys=True),flush=True)
except BaseException as exc:
    frames=[]
    tb=exc.__traceback__
    while tb is not None:
        name=Path(tb.tb_frame.f_code.co_filename).name
        if name.endswith(".py") and name.replace("_","").replace(".","").isalnum():
            frames.append({"file":name[:80],"line":tb.tb_lineno})
        tb=tb.tb_next
    print("MSW_UPGRADE_NEW_FIXTURE_ERROR "+json.dumps({"phase":phase,"type":type(exc).__name__,"frames":frames[-8:]}),flush=True)
    raise SystemExit(1)
'''
def note(event,**fields):
    print("MSWHERMES0234",event,json.dumps(fields,sort_keys=True,ensure_ascii=True,separators=(",",":"))[:6500],flush=True)

def regular(path,cap):
    info=path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size>cap:raise ValueError("unsafe_file")
    return path.read_bytes()

def real_dir(path):
    return path.is_dir() and not path.is_symlink() and path.resolve()==path

def blob(raw):
    return hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()

def digest(path,cap=10000000):
    return hashlib.sha256(regular(path,cap)).hexdigest()

def run(argv,cwd,env,seconds,label):
    # Bound CPU priority, wall time and volume free space; never cancel another
    # process or modify an old environment. No output containing secrets logged.
    started=time.monotonic()
    with tempfile.TemporaryFile(dir=STATE) as output:
        p=subprocess.Popen(argv,cwd=cwd,env=env,stdin=subprocess.DEVNULL,stdout=output,stderr=subprocess.STDOUT,start_new_session=True)
        stop_reason=None
        while p.poll() is None:
            if time.monotonic()-started>seconds:stop_reason="timeout"
            elif shutil.disk_usage(BASE).free<RESERVE:stop_reason="disk_reserve"
            if stop_reason:
                try:os.killpg(p.pid,signal.SIGTERM)
                except ProcessLookupError:pass
                try:p.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    try:os.killpg(p.pid,signal.SIGKILL)
                    except ProcessLookupError:pass
                    p.wait(timeout=5)
                break
            time.sleep(0.5)
        output.seek(0,2);length=output.tell();output.seek(max(0,length-16000))
        raw=output.read(16000)
        if stop_reason:note("HOLD",step=label,reason=stop_reason,free_bytes=shutil.disk_usage(BASE).free);raise RuntimeError(stop_reason)
        if p.returncode:
            # Only error categories and fixed fixture markers, no command output.
            data=raw.decode("utf-8","replace")
            code=next((x for x in ("No space left on device","No solution found","Failed to download","Failed to build","could not resolve host","Authentication failed","not found","PermissionError","ModuleNotFoundError","ImportError","AttributeError","AssertionError") if x.lower() in data.lower()),"nonzero")
            detail=[]
            for l in data.splitlines():
                if l.startswith("MSW_UPGRADE_NEW_FIXTURE_ERROR "):
                    try:detail.append(json.loads(l.split(" ",1)[1]))
                    except ValueError:pass
            note("HOLD",step=label,returncode=p.returncode,error_category=code,fixture_error=detail[:2])
            raise RuntimeError("step_failed")
        note("STEP_OK",step=label,seconds=round(time.monotonic()-started,1),free_bytes=shutil.disk_usage(BASE).free)
        return raw.decode("utf-8","replace")

def find_uv():
    c=[]
    found=shutil.which("uv")
    if found:c.append(Path(found))
    c.extend([OLDPY.parent/"uv",LIVE/"tools/uv",LIVE/"tools/uv/bin/uv",LIVE/"bin/uv",BASE/"bin/uv"])
    root=LIVE/"tools/uv"
    if root.is_dir() and not root.is_symlink():
        for d in list(root.iterdir())[:20]:
            if d.is_dir() and not d.is_symlink():c.extend([d/"uv",d/"bin/uv"])
    for p in c:
        if p.is_file() and os.access(p,os.X_OK):
            resolved=p.resolve()
            if any(resolved.is_relative_to(q) for q in (Path("/usr"),Path("/opt/render"),BASE)) and resolved.is_file():
                return str(resolved)
    return None

UV_ARTIFACTS={
    "x86_64":("uv-x86_64-unknown-linux-gnu.tar.gz","f68d291c75783122dad58ab77def0e13f3233f358731db5d6d7e8715603b928f"),
    "aarch64":("uv-aarch64-unknown-linux-gnu.tar.gz","4bb69cf95ed13f23713bb7bc09f241896ea0c75b7c557e615a20604b82f9c403"),
}
class ArtifactRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        u=urlsplit(newurl)
        if u.scheme!="https" or u.hostname not in ("github.com","release-assets.githubusercontent.com","objects.githubusercontent.com") or u.username or u.password or u.port not in (None,443):
            raise ValueError("unapproved_artifact_redirect")
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def acquire_pinned_uv():
    # Version and SHA256 taken from official Hermes v0.23.4 pm/lock.json.
    # Do not call the live PM installer or modify its tool store.
    if platform.system()!="Linux" or platform.machine() not in UV_ARTIFACTS or platform.libc_ver()[0]!="glibc":
        raise ValueError("unsupported_uv_platform")
    filename,wanted=UV_ARTIFACTS[platform.machine()]
    tool_dir=STATE/"pinned-tools";tool_dir.mkdir(mode=0o700,exist_ok=True)
    if not real_dir(tool_dir):raise ValueError("tool_path")
    dest=tool_dir/"uv"
    if os.path.lexists(dest):raise ValueError("existing_unverified_uv")
    url="https://github.com/astral-sh/uv/releases/download/0.13.5/"+filename
    op=build_opener(ProxyHandler({}),HTTPSHandler(context=ssl.create_default_context()),ArtifactRedirect())
    started=time.monotonic();n=0;h=hashlib.sha256()
    with tempfile.TemporaryDirectory(prefix="uv-artifact-",dir=STATE) as folder:
        archive=Path(folder)/"uv.tar.gz"
        with op.open(Request(url,headers={"User-Agent":"MSW-Hermes-Upgrade/1"}),timeout=15) as resp,archive.open("xb") as out:
            if resp.status!=200:raise ValueError("uv_download_status")
            while True:
                if time.monotonic()-started>60:raise TimeoutError("uv_download_budget")
                if shutil.disk_usage(BASE).free<RESERVE:raise RuntimeError("disk_reserve")
                data=resp.read(65536)
                if not data:break
                n+=len(data)
                if n>50000000:raise ValueError("uv_archive_limit")
                h.update(data);out.write(data)
        if h.hexdigest()!=wanted:raise ValueError("uv_archive_sha256")
        expected=filename[:-7]+"/uv"
        with tarfile.open(archive,mode="r:gz") as t:
            members=t.getmembers()
            if len(members)>16:raise ValueError("uv_archive_members")
            found=[m for m in members if m.name==expected or m.name=="./"+expected]
            if len(found)!=1 or not found[0].isfile() or not 1<=found[0].size<=100000000:raise ValueError("uv_binary_entry")
            with t.extractfile(found[0]) as src,dest.open("xb") as out:
                shutil.copyfileobj(src,out,length=65536)
            if dest.stat().st_size!=found[0].size:raise ValueError("uv_binary_size")
        dest.chmod(0o700)
    note("UV_ARTIFACT_VERIFIED",version="0.13.5",archive_sha256=wanted,downloaded_bytes=n,isolated=True)
    return str(dest)

def collect_manifest_checks():
    from hermes_yaml import safe_load
    config=safe_load(regular(LIVE/"config.yaml",10000000))
    enabled=set((config.get("plugins") or {}).get("enabled") or [])
    rows=[]
    for name in sorted(enabled):
        if not isinstance(name,str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,100}",name):continue
        folder=LIVE/"plugins"/name
        if not real_dir(folder):continue
        f=folder/"plugin.yaml"
        if not f.is_file():f=folder/"plugin.json"
        if not f.is_file() or f.is_symlink():continue
        m=safe_load(regular(f,1000000))
        hooks=m.get("provides_hooks") or m.get("hooks") or []
        if not isinstance(hooks,list) or not all(isinstance(h,str) and len(h)<100 for h in hooks):raise ValueError("manifest_hooks")
        rows.append({"name":name,"requires_hermes":str(m.get("requires_hermes") or "")[:200],"hooks":hooks})
    return rows

def main():
    if os.getenv("RENDER_SERVICE_ID")!=SERVICE:return
    os.umask(0o077)
    if not real_dir(BASE) or not real_dir(LIVE) or not real_dir(OLD) or not OLDPY.is_file():return note("HOLD",reason="runtime_paths")
    if sys.version_info[:2]!=(3,14):return note("HOLD",reason="python_version",current="%d.%d"%sys.version_info[:2])
    if shutil.disk_usage(BASE).free<RESERVE:return note("HOLD",reason="disk_reserve",free_bytes=shutil.disk_usage(BASE).free)
    STATE.mkdir(mode=0o700,exist_ok=True)
    if not real_dir(STATE) or STATE.stat().st_uid!=os.geteuid() or STATE.stat().st_mode&0o077:return note("HOLD",reason="state_permissions")
    with os.fdopen(os.open(STATE/"lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600),"w") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        receipt=STATE/"receipt.json"
        if receipt.exists():
            r=json.loads(regular(receipt,100000))
            if r.get("revision")==TARGET and (ENV/"bin/python").is_file() and all(blob(regular(RELEASE/p,3000000))==h for p,h in PINS.items()):
                return note("DONE",reason="existing_candidate",state=r.get("state"),engine_switched=False)
            return note("HOLD",reason="candidate_drift")
        attempt=STATE/"attempt.json"
        retry=attempt.exists()
        fixture=FIXTURE
        retry_marker=STATE/"retry-import-audit-v2.json"
        git=shutil.which("git");uv=find_uv()
        if not git:return note("HOLD",reason="git_unavailable")
        if retry:
            prior=json.loads(regular(attempt,100000))
            if prior!={"revision":TARGET,"phase":"candidate_install","engine_switched":False}:
                return note("HOLD",reason="unrecognized_prior_attempt")
            if os.path.lexists(retry_marker):return note("HOLD",reason="review_retry_receipt")
            if not all(real_dir(p) for p in (RELEASE,ENV,FIXTURE)) or not (ENV/"bin/python").is_file() or not (FIXTURE/"state.db").is_file():
                return note("HOLD",reason="prior_install_incomplete")
            fixture=STATE/"fixture-home-import-audit-v2"
            if os.path.lexists(fixture):return note("HOLD",reason="retry_fixture_exists")
            cached_uv=STATE/"pinned-tools"/"uv"
            if cached_uv.is_file() and not cached_uv.is_symlink() and real_dir(cached_uv.parent):
                uv=str(cached_uv)
        else:
            if shutil.disk_usage(BASE).free<2600000000:return note("HOLD",reason="initial_disk_reserve",free_bytes=shutil.disk_usage(BASE).free)
            if any(os.path.lexists(p) for p in (RELEASE,ENV,FIXTURE)):return note("HOLD",reason="candidate_path_exists")
            with attempt.open("x") as f:json.dump(dict(revision=TARGET,phase="candidate_install",engine_switched=False),f)
        oldhash=digest(LIVE/"config.yaml")
        for folder in (STATE/"git-home",STATE/"empty-template",STATE/"tmp"):
            folder.mkdir(mode=0o700,exist_ok=retry)
            if not real_dir(folder) or folder.stat().st_uid!=os.geteuid() or folder.stat().st_mode&0o077:
                raise ValueError("unsafe_working_directory")
        env={"PATH":str(OLDPY.parent)+":/usr/local/bin:/usr/bin:/bin","HOME":str(STATE/"git-home"),"XDG_CONFIG_HOME":str(STATE/"git-home"),"TMPDIR":str(STATE/"tmp"),"LANG":"C.UTF-8","LC_ALL":"C.UTF-8","PYTHONNOUSERSITE":"1","PYTHONDONTWRITEBYTECODE":"1","GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null","GIT_TERMINAL_PROMPT":"0","GIT_ASKPASS":"/bin/false","GIT_OPTIONAL_LOCKS":"0","UV_NO_CACHE":"1","UV_NO_PROGRESS":"1","UV_PYTHON_DOWNLOADS":"never","UV_LINK_MODE":"copy","UV_CONCURRENT_DOWNLOADS":"2","UV_CONCURRENT_INSTALLS":"1","UV_PROJECT_ENVIRONMENT":str(ENV)}
        os.nice(8)
        if uv:
            try:
                uv_ok=run([uv,"--version"],STATE,env,10,"existing_uv_version").strip().startswith("uv 0.13.5")
            except RuntimeError:uv_ok=False
            if not uv_ok:uv=None
        if not uv and retry:return note("HOLD",reason="prior_uv_not_available")
        if not uv:
            try:uv=acquire_pinned_uv()
            except Exception as exc:
                status=getattr(exc,"code",None)
                return note("HOLD",reason="pinned_uv_acquisition",error_type=type(exc).__name__,http_status=status if type(status) is int else None)
        if not run([uv,"--version"],STATE,env,10,"pinned_uv_version").strip().startswith("uv 0.13.5"):
            return note("HOLD",reason="uv_version_mismatch")
        opts=[git,"-c","core.hooksPath=/dev/null","-c","credential.helper=","-c","protocol.file.allow=never","-c","protocol.ext.allow=never"]
        if retry:
            note("RETRY_VERIFY",target="0.23.4",engine_switched=False,free_bytes=shutil.disk_usage(BASE).free)
            actual=run(opts+["rev-parse","HEAD"],RELEASE,env,10,"retry_commit_identity").strip()
            tree=run(opts+["rev-parse","HEAD^{tree}"],RELEASE,env,10,"retry_tree_identity").strip()
            if actual!=TARGET or tree!=TREE:raise ValueError("retry_release_identity")
            if run(opts+["status","--porcelain=v1","--untracked-files=all","--ignored=matching"],RELEASE,env,20,"retry_checkout_clean").strip():
                raise ValueError("retry_checkout_drift")
            if not all(blob(regular(RELEASE/p,3000000))==h for p,h in PINS.items()):raise ValueError("retry_release_file_pin")
            offline_env=dict(env,UV_OFFLINE="1")
            run([uv,"sync","--check","--frozen","--no-dev","--no-install-project","--no-build","--extra","mcp","--extra","web","--python",str(OLDPY)],RELEASE,offline_env,90,"retry_frozen_dependencies_check")
            with retry_marker.open("x") as f:
                json.dump(dict(revision=TARGET,phase="synthetic_fixture_retry",engine_switched=False),f)
            note("RETRY_SOURCE_VERIFIED",revision=TARGET,tree=TREE,critical_pins=len(PINS),reused_existing_environment=True)
        else:
            RELEASE.mkdir(mode=0o700)
            note("START",target="0.23.4",revision=TARGET,free_bytes=shutil.disk_usage(BASE).free,engine_switched=False)
            run(opts+["init","--template="+str(STATE/"empty-template")],RELEASE,env,15,"git_init")
            run(opts+["fetch","--depth=1","--no-tags",URL,"refs/tags/"+TAG+":refs/tags/"+TAG],RELEASE,env,120,"pinned_git_fetch")
            actual=run(opts+["rev-parse","refs/tags/"+TAG+"^{commit}"],RELEASE,env,10,"tag_identity").strip()
            tree=run(opts+["rev-parse",TARGET+"^{tree}"],RELEASE,env,10,"tree_identity").strip()
            if actual!=TARGET or tree!=TREE:raise ValueError("release_identity")
            run(opts+["checkout","--detach",TARGET],RELEASE,env,90,"checkout")
            if not all(blob(regular(RELEASE/p,3000000))==h for p,h in PINS.items()):raise ValueError("release_file_pin")
            note("SOURCE_VERIFIED",revision=TARGET,tree=TREE,critical_pins=len(PINS),lock_verified=True)
            # Frozen official resolution; only wheels, no sdist build, no editable
            # installation or dependency mutation of the old runtime. The candidate
            # imports its source directly for these offline regression tests.
            run([uv,"sync","--frozen","--no-dev","--no-install-project","--no-build","--extra","mcp","--extra","web","--python",str(OLDPY)],RELEASE,env,300,"frozen_candidate_dependencies")
        if not (ENV/"bin/python").is_file():raise ValueError("candidate_interpreter")
        fixture.mkdir(mode=0o700)
        rows=collect_manifest_checks()
        if len(rows)<100:raise ValueError("incomplete_plugin_inventory")
        (fixture/"plugin-manifest-checks.json").write_text(json.dumps(rows,sort_keys=True))
        testenv=dict(env,HOME=str(fixture),HERMES_HOME=str(fixture),HERMES_ENABLE_PROJECT_PLUGINS="0")
        oldout=run([str(OLDPY),"-I","-B","-u","-c",OLD_FIXTURE,str(OLD),str(fixture)],OLD,testenv,35,"old_runtime_synthetic_fixture")
        if "MSW_UPGRADE_OLD_FIXTURE_OK" not in oldout:raise ValueError("old_fixture_receipt")
        newout=run([str(ENV/"bin/python"),"-I","-B","-u","-c",NEW_FIXTURE,str(RELEASE),str(fixture)],RELEASE,testenv,75,"candidate_native_migration_and_api")
        proofs=[json.loads(line.split(" ",1)[1]) for line in newout.splitlines() if line.startswith("MSW_UPGRADE_NEW_FIXTURE ")]
        if len(proofs)!=1 or proofs[0].get("version")!="0.23.4" or proofs[0].get("commit")!=TARGET:raise ValueError("candidate_fixture_receipt")
        proof=proofs[0]
        config_same=digest(LIVE/"config.yaml")==oldhash
        if not config_same:raise ValueError("live_config_changed_during_test")
        report=dict(state="candidate_ready" if proof.get("manifest_issue_count")==0 else "candidate_hold_manifest_issues",version="0.23.4",revision=TARGET,tree=TREE,proof=proof,source_pins=PINS,live_config_unchanged=config_same,engine_switched=False,production_database_modified=False,rollback_runtime_preserved=OLDPY.is_file(),required_cutover="review and migrate pinned supervisor/native adapters before production switch")
        with receipt.open("x") as f:json.dump(report,f,sort_keys=True)
        note("CANDIDATE_TESTED",**report)
if __name__=="__main__":
    try:main()
    except Exception as exc:note("STOP",reason=type(exc).__name__)
