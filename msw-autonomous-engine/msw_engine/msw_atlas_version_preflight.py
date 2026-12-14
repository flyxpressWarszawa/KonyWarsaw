"""Static, isolated staging of the four version-blocked Atlas candidates.

Uses exact Git blob pins and the official v0.23.4 source API. Never changes the
running Hermes version, production plugin configuration or installed packages.
No model requests or credential reads. All acquired code remains inert.
"""
import ast, fcntl, hashlib, json, os, re, shutil, ssl, stat, tempfile, time, tomllib
from pathlib import Path, PurePosixPath
from urllib.request import build_opener, HTTPSHandler, ProxyHandler, HTTPRedirectHandler, Request
from zipfile import ZipFile
from importlib.metadata import version,PackageNotFoundError
BASE=Path("/var/data/msw-hermes")
STATE=BASE/"atlas-version-preflight-20261214-r1"
ATLAS=BASE/"atlas-20261214-a2"
SERVICE="srv-dbltdb9srm7s73ec0v00"
PIN="af3684be48f1455d80fc75b063acfa2cb7e9bc7b"
TARGET="8fc0374447313e276f6b9a2764bfc750190c966a"
EXPECTED={
"agentiker-code-intel":("IVRZ-da/agentiker-code-intel","44adf76c1e4b9649333f24011f3972e8a1999405","",">=0.23.1"),
"agentiker-scout":("IVRZ-da/agentiker-scout","eaec69744815810f073a3d285071c1f4a571c577","",">=0.23.1"),
"agentiker-plan-follow":("IVRZ-da/agentiker-plan-follow","dd4a763ca76f88a302eed51ab3f1551dc499a89b","",">=0.23.1"),
"atlara-provider":("Atlara/hermes-atlara-provider","a15e76b40a47bd8a12bd9c66bdcada6e794c4708","model-providers/atlara/",">=0.23.4"),
}
def note(event,**fields):
    print("MSWATLASVERSION",event,json.dumps(fields,sort_keys=True,ensure_ascii=True,separators=(",",":"))[:6500],flush=True)

def blob(data):
    return hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()

def real_dir(path):
    return path.is_dir() and not path.is_symlink() and path.resolve()==path

def regular(path,cap):
    s=path.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or s.st_size>cap:raise ValueError("unsafe_file")
    return path.read_bytes()

def relpath(value):
    if not isinstance(value,str) or not value or len(value)>400 or "\\" in value or "\x00" in value:raise ValueError("path")
    if any(not p or p in (".","..",".git") or any(ord(c)<32 for c in p) for p in value.split("/")):raise ValueError("path_component")
    return PurePosixPath(value)

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):raise ValueError("unexpected_redirect")

def fetch(url,cap):
    op=build_opener(ProxyHandler({}),HTTPSHandler(context=ssl.create_default_context()),NoRedirect())
    started=time.monotonic();parts=[];count=0
    with op.open(Request(url,headers={"User-Agent":"MSW-Atlas-Version-Preflight/1"}),timeout=15) as response:
        if response.status!=200 or response.geturl()!=url:raise ValueError("download_status")
        while True:
            if time.monotonic()-started>40:raise TimeoutError("download_budget")
            chunk=response.read(65536)
            if not chunk:break
            count+=len(chunk)
            if count>cap:raise ValueError("download_limit")
            parts.append(chunk)
    return b"".join(parts)

def unpack(spec,work):
    data=fetch("https://codeload.github.com/"+spec["repository"]+"/zip/"+spec["revision"],12000000)
    archive=work/"source.zip";archive.write_bytes(data);del data
    source=work/"source";source.mkdir(mode=0o700)
    files={p:(h,n) for p,h,n in spec["files"]}
    excluded={p:(h,n) for p,h,n in spec["excluded_symlinks"]}
    written=set();omitted=set();total=0;root=None
    with ZipFile(archive) as z:
        infos=z.infolist()
        if len(infos)>2500:raise ValueError("entry_limit")
        for item in infos:
            raw=item.filename.rstrip("/");parts=relpath(raw).parts
            if root is None:root=parts[0]
            if parts[0]!=root:raise ValueError("archive_root")
            if item.is_dir():continue
            if len(parts)<2:raise ValueError("archive_path")
            relative="/".join(parts[1:]);prefix=spec["prefix"]
            if prefix and not relative.startswith(prefix):continue
            relative=relative[len(prefix):];rel=relpath(relative)
            mode=(item.external_attr>>16)&0o170000
            if relative in excluded:
                h,n=excluded[relative]
                if relative in omitted or relative!=".githooks/pre-commit" or mode!=stat.S_IFLNK or item.file_size!=n or n>512:raise ValueError("excluded_symlink")
                with z.open(item) as f:raw=f.read(n+1)
                if len(raw)!=n or blob(raw)!=h:raise ValueError("excluded_symlink_pin")
                omitted.add(relative);continue
            if relative not in files or relative in written or mode not in (0,stat.S_IFREG):raise ValueError("unapproved_entry")
            h,n=files[relative]
            if item.file_size!=n or n>5000000:raise ValueError("file_size")
            total+=n
            if total>spec["total"] or total>4000000:raise ValueError("expanded_limit")
            with z.open(item) as f:raw=f.read(n+1)
            if len(raw)!=n or blob(raw)!=h:raise ValueError("blob_pin")
            p=source.joinpath(*rel.parts);p.parent.mkdir(parents=True,mode=0o700,exist_ok=True)
            with p.open("xb") as f:f.write(raw)
            p.chmod(0o600);written.add(relative)
    if written!=set(files) or omitted!=set(excluded) or total!=spec["total"]:raise ValueError("incomplete_tree")
    archive.unlink()
    return source,total,len(written),len(omitted)

def ast_hooks(source):
    tree=ast.parse(source)
    for node in tree.body:
        if isinstance(node,ast.AnnAssign) and isinstance(node.target,ast.Name) and node.target.id=="VALID_HOOKS":
            values=ast.literal_eval(node.value)
            if isinstance(values,set) and all(isinstance(x,str) for x in values):return values
    raise ValueError("target_hooks_missing")

def requirements(raw):
    from packaging.requirements import Requirement
    from packaging.version import Version
    result=[]
    for value in raw:
        req=Requirement(value)
        if req.marker and not req.marker.evaluate():continue
        try:
            actual=version(req.name)
            ok=req.specifier.contains(Version(actual),prereleases=True) if req.specifier else True
        except PackageNotFoundError:
            actual=None;ok=False
        except Exception:
            actual=None;ok=False
        result.append(dict(requirement=str(req),installed=actual,compatible=ok))
    return result

def source_syntax(root):
    count=0;bad=[]
    for path in sorted(root.rglob("*.py")):
        rel=path.relative_to(root)
        # Runtime Python only; no test fixture execution.
        if set(rel.parts)&{"tests","test","examples","docs",".githooks","fixtures","scripts"}:continue
        try:ast.parse(regular(path,5000000).decode("utf-8-sig"),filename=str(rel));count+=1
        except (SyntaxError,UnicodeError,ValueError) as exc:bad.append(dict(file=str(rel),type=type(exc).__name__))
    return count,bad[:20]

def main():
    if os.getenv("RENDER_SERVICE_ID")!=SERVICE:return
    os.umask(0o077)
    if not real_dir(BASE) or not real_dir(ATLAS):return note("HOLD",reason="runtime")
    if shutil.disk_usage(BASE).free<1100000000:return note("HOLD",reason="disk_reserve")
    STATE.mkdir(mode=0o700,exist_ok=True)
    if not real_dir(STATE) or STATE.stat().st_uid!=os.geteuid() or STATE.stat().st_mode&0o077:return note("HOLD",reason="state_permissions")
    with os.fdopen(os.open(STATE/"lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600),"w") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        receipt=STATE/"report.json"
        if receipt.exists():
            if receipt.is_symlink():return note("HOLD",reason="report_path")
            old=json.loads(regular(receipt,1000000))
            return note("DONE",reason="existing_preflight",target=old.get("target_version"),verified_candidates=old.get("verified_candidates"),native_enabled=0)
        raw=regular(Path(__file__).with_name("msw_atlas_version_preflight_pins.json"),100000)
        if blob(raw)!=PIN:return note("HOLD",reason="manifest_pin")
        doc=json.loads(raw);target=doc["target"];specs=doc["candidates"]
        if doc.get("schema")!="msw.atlas.version-preflight.v1" or target["repository"]!="NousResearch/hermes-agent" or target["revision"]!=TARGET or target["version"]!="0.23.4":return note("HOLD",reason="target_pin")
        if len(specs)!=4 or {x["name"] for x in specs}!=set(EXPECTED) or sum(x["total"] for x in specs)>9000000:return note("HOLD",reason="candidate_manifest")
        for spec in specs:
            if tuple(spec[k] for k in ("repository","revision","prefix","requires_hermes"))!=EXPECTED[spec["name"]]:return note("HOLD",reason="candidate_pin")
            rows=spec["files"]+spec["excluded_symlinks"]
            if len(rows)>300 or len({x[0] for x in rows})!=len(rows) or sum(x[2] for x in spec["files"])!=spec["total"]:return note("HOLD",reason="file_manifest")
            for p,h,n in rows:
                relpath(p)
                if not re.fullmatch(r"[a-f0-9]{40}",h) or type(n) is not int or not 0<=n<=5000000:return note("HOLD",reason="file_pin")
            if any(x[0]!=".githooks/pre-commit" or x[2]>512 for x in spec["excluded_symlinks"]):return note("HOLD",reason="symlink_manifest")
        from hermes_yaml import safe_load
        from tools.plugin_guard import scan_plugin,PLUGIN_SCANNER_VERSION
        from packaging.specifiers import SpecifierSet
        from packaging.version import Version
        from hermes_cli.plugins_manifest import running_hermes_version
        current=running_hermes_version()
        # Fetch only the pinned API files needed for static compatibility checks.
        allowed={"pyproject.toml","hermes_cli/plugins.py","hermes_cli/plugins_manifest.py","hermes_cli/plugins_admission.py","hermes_cli/plugins_registrars.py","hermes_cli/plugins_capability_ctx.py","providers/__init__.py","providers/base.py"}
        if {x[0] for x in target["files"]}!=allowed or len(target["files"])!=len(allowed):return note("HOLD",reason="target_files")
        target_dir=STATE/"target-api";target_dir.mkdir(mode=0o700,exist_ok=True)
        for p,h,_ in target["files"]:
            rel=relpath(p);dest=target_dir.joinpath(*rel.parts)
            if not re.fullmatch(r"[a-f0-9]{40}",h):return note("HOLD",reason="target_blob")
            if dest.exists():data=regular(dest,200000)
            else:
                candidate=BASE/"upgrade-0.23.4-8fc037444731-r1/release"
                candidate_file=candidate.joinpath(*rel.parts)
                if candidate_file.is_file() and not candidate_file.is_symlink() and candidate_file.resolve()==candidate_file:
                    data=regular(candidate_file,200000)
                else:
                    try:
                        data=fetch("https://raw.githubusercontent.com/NousResearch/hermes-agent/"+TARGET+"/"+p,200000)
                    except Exception as exc:
                        status=getattr(exc,"code",None)
                        return note("HOLD",reason="target_source_unavailable",file=p,error_type=type(exc).__name__,http_status=status if type(status) is int else None)
                if blob(data)!=h:return note("HOLD",reason="target_blob_mismatch",file=p)
                dest.parent.mkdir(parents=True,mode=0o700,exist_ok=True)
                with dest.open("xb") as f:f.write(data)
            if blob(data)!=h:return note("HOLD",reason="target_blob_drift",file=p)
        hooks=ast_hooks(regular(target_dir/"hermes_cli/plugins.py",200000).decode("utf-8"))
        pyp=tomllib.loads(regular(target_dir/"pyproject.toml",200000).decode("utf-8"))
        hostdeps=requirements(pyp["project"]["dependencies"])
        missing=[x for x in hostdeps if not x["compatible"]]
        provider_ast=ast.parse(regular(target_dir/"providers/base.py",200000).decode("utf-8"))
        provider_base=any(isinstance(x,ast.ClassDef) and x.name=="ProviderProfile" for x in provider_ast.body)
        note("TARGET_STATIC_PASS",current=current,target="0.23.4",source_files=len(allowed),hooks=len(hooks),provider_base=provider_base,core_deps_checked=len(hostdeps),current_dependency_differences=len(missing),engine_switched=False)
        receipts={r["plugin"]:r for r in (json.loads(l) for l in regular(ATLAS/"receipts.jsonl",10000000).decode().splitlines() if l.strip()) if isinstance(r.get("plugin"),str)}
        reports=[]
        for spec in specs:
            name=spec["name"];dest=STATE/name
            try:
                rec=receipts.get(name,{})
                if rec.get("revision")!=spec["revision"] or rec.get("status")!="NEEDS_NEWER_HERMES":raise ValueError("original_receipt")
                if dest.exists():
                    if not real_dir(dest):raise ValueError("review_path")
                    report=json.loads(regular(dest/"review.json",1000000))
                    if report.get("revision")!=spec["revision"]:raise ValueError("review_drift")
                    reports.append(report);note("EXISTING",name=name);continue
                with tempfile.TemporaryDirectory(prefix=name+"-",dir=STATE) as folder:
                    work=Path(folder);source,total,count,skipped=unpack(spec,work)
                    manifest=safe_load(regular(source/"plugin.yaml",100000))
                    if manifest.get("name")!=name or manifest.get("requires_hermes")!=spec["requires_hermes"]:raise ValueError("manifest_drift")
                    minspec=SpecifierSet(spec["requires_hermes"])
                    target_ok=minspec.contains(Version("0.23.4"),prereleases=True)
                    current_ok=minspec.contains(Version(current),prereleases=True)
                    declared=set(manifest.get("provides_hooks") or manifest.get("hooks") or [])
                    unknown=sorted(declared-hooks)
                    deps=requirements(manifest.get("python_dependencies") or [])
                    syntax,bad=source_syntax(source)
                    scan=scan_plugin(source)
                    findings=[dict(file=f.file,line=f.line,id=f.pattern_id,severity=f.severity) for f in scan.findings]
                    report=dict(name=name,revision=spec["revision"],source_verified=True,files_verified=count,bytes_verified=total,excluded_git_hook_symlinks=skipped,requires_hermes=spec["requires_hermes"],current_version_allowed=current_ok,target_version_allowed=target_ok,unknown_target_hooks=unknown,current_dependency_results=deps,runtime_python_files_parsed=syntax,syntax_failures=bad,scanner=PLUGIN_SCANNER_VERSION,verdict=scan.verdict,findings=findings,requires_external_auth=bool(manifest.get("requires_env") or manifest.get("requires_auth")),native_enabled=False,code_executed=False)
                    review=work/"review";review.mkdir(mode=0o700);os.rename(source,review/"source")
                    with (review/"review.json").open("x") as f:json.dump(report,f,sort_keys=True)
                    if os.path.lexists(dest):raise ValueError("concurrent")
                    os.rename(review,dest);reports.append(report)
                    note("CANDIDATE_VERIFIED",name=name,files=count,excluded_symlinks=skipped,bytes=total,version_gate_target=target_ok,version_gate_current=current_ok,unknown_hooks=unknown,missing_or_incompatible_deps=[x for x in deps if not x["compatible"]],syntax_failures=len(bad),scanner=scan.verdict,findings_count=len(findings),requires_external_auth=report["requires_external_auth"],native_enabled=False)
            except Exception as exc:
                note("HOLD",name=name,reason=type(exc).__name__,failure_code=str(exc) if isinstance(exc,ValueError) and str(exc) in {"original_receipt","review_path","review_drift","entry_limit","archive_root","archive_path","excluded_symlink","excluded_symlink_pin","unapproved_entry","file_size","expanded_limit","blob_pin","incomplete_tree","manifest_drift","concurrent","download_limit"} else None)
        result=dict(target_version="0.23.4",target_revision=TARGET,current_version=current,verified_candidates=len(reports),core_dependency_results=hostdeps,candidates=reports,native_enabled=0,engine_switched=False,production_config_changed=False)
        with receipt.open("x") as f:json.dump(result,f,sort_keys=True)
        note("COMPLETE",target="0.23.4",verified_candidates=len(reports),target_version_gates=sum(bool(x.get("target_version_allowed")) for x in reports),core_dependency_differences=len(missing),native_enabled=0,engine_switched=False,config_changed=False)
if __name__=="__main__":
    try:main()
    except Exception as exc:note("STOP",reason=type(exc).__name__)
