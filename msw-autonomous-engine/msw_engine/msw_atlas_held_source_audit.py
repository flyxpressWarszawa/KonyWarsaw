"""Restore pinned held Atlas sources in non-executable private review storage.

No plugin installation, imports from downloaded code, runtime dependency changes,
credential access or production configuration changes. Source archives are
verified against an independently pinned complete Git file manifest.
"""
import fcntl, hashlib, io, json, os, re, shutil, ssl, stat, tempfile, time
from pathlib import Path, PurePosixPath
from urllib.request import build_opener, HTTPSHandler, ProxyHandler, HTTPRedirectHandler, Request
from urllib.error import URLError
from zipfile import ZipFile
BASE=Path("/var/data/msw-hermes")
STATE=BASE/"atlas-held-review-20261214-r1"
SERVICE="srv-dbltdb9srm7s73ec0v00"
ATLAS=BASE/"atlas-20261214-a2"
MANIFEST_PIN="6a8040c91e43cc51a8a1a4d8d55dde0920979424"
CAP_ARCHIVE=30000000
# Full LitHermes repository is ~56.5 MB uncompressed; only the 23.4 MB
# exact plugin subtree may be extracted. Other archive limits unchanged.
LITHERMES_ARCHIVE_CAP=65000000
CAP_TOTAL=45000000
EXPECTED={
"ai-usage-monitor":("masterlf/hermes-ai-usage","60627f37fbfcd576ed930b9853372dfe3f269f43","","CAUTION"),
"codex-chat-look":("FPSUnleashed/hermes-codex-skin","fec73c8a8c837ee905a0f1fdebbaae7d680002ef","codex-chat-look/","CAUTION"),
"mock-review":("apelabs-dev/hermes-mock-review","e66a19990d2799e90c8a3e80c77d3dc25b300bc2","","CAUTION"),
"lithermes":("wjgoarxiv/lithermes","3a0d3ee1cd521f5c37e5be2da97fde21f2667d1e","packages/lithermes-installer/assets/lithermes-plugin/","CAUTION"),
"fish-audio":("fishaudio/fish-audio-hermes","539cf6fdf455d860dd62cdd9a392cf5a798e4207","","SOURCE_CHANGED"),
}
def note(event,**details):
    print("MSWATLASHELDREVIEW",event,json.dumps(details,sort_keys=True,ensure_ascii=True,separators=(",",":"))[:6500],flush=True)

def blob(data):
    return hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()

def regular(path,cap):
    s=path.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or s.st_size>cap:raise ValueError("unsafe_file")
    return path.read_bytes()

def real_dir(path):
    return path.is_dir() and not path.is_symlink() and path.resolve()==path

def relpath(text):
    if not isinstance(text,str) or not text or len(text)>400 or "\\" in text or "\x00" in text:
        raise ValueError("path")
    parts=text.split("/")
    if any(not p or p in (".","..") or p==".git" or any(ord(c)<32 for c in p) for p in parts):
        raise ValueError("path_component")
    return PurePosixPath(text)

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):raise ValueError("unexpected_redirect")

def acquire(spec,work):
    # Only independently pinned, public GitHub repositories and full commit SHAs.
    # No auth headers, browser session, ambient proxy, or private source uploads.
    url="https://codeload.github.com/"+spec["repository"]+"/zip/"+spec["revision"]
    opener=build_opener(ProxyHandler({}),HTTPSHandler(context=ssl.create_default_context()),NoRedirect())
    archive=work/"source.zip";size=0;started=time.monotonic()
    cap=LITHERMES_ARCHIVE_CAP if spec["name"]=="lithermes" and spec["revision"]==EXPECTED["lithermes"][1] else CAP_ARCHIVE
    with opener.open(Request(url,headers={"User-Agent":"MSW-Atlas-Source-Review/1","Accept":"application/zip"}),timeout=15) as response:
        if response.status!=200 or response.geturl()!=url:raise ValueError("download_status")
        with archive.open("xb") as target:
            while True:
                if time.monotonic()-started>45:raise TimeoutError("download_budget")
                chunk=response.read(65536)
                if not chunk:break
                size+=len(chunk)
                if size>cap:raise ValueError("archive_limit")
                target.write(chunk)
    stage=work/"source";stage.mkdir(mode=0o700)
    expected={path:(digest,length) for path,digest,length in spec["files"]}
    written=set();total=0;root=None
    with ZipFile(archive) as z:
        infos=z.infolist()
        if len(infos)>15000:raise ValueError("archive_entries")
        for item in infos:
            raw=item.filename.rstrip("/")
            parts=relpath(raw).parts
            if root is None:root=parts[0]
            if parts[0]!=root:raise ValueError("archive_root")
            if item.is_dir():continue
            if len(parts)<2:raise ValueError("archive_file_root")
            relative="/".join(parts[1:])
            prefix=spec["prefix"]
            if prefix and not relative.startswith(prefix):continue
            relative=relative[len(prefix):]
            rel=relpath(relative)
            if relative not in expected or relative in written:raise ValueError("unexpected_archive_entry")
            mode=(item.external_attr>>16)&0o170000
            if mode not in (0,stat.S_IFREG):raise ValueError("nonregular_archive_entry")
            digest,length=expected[relative]
            if item.file_size!=length or length>10000000:raise ValueError("file_size")
            total+=length
            if total>spec["total"] or total>CAP_TOTAL:raise ValueError("expanded_limit")
            with z.open(item) as source:data=source.read(length+1)
            if len(data)!=length or blob(data)!=digest:raise ValueError("git_blob_mismatch")
            output=stage.joinpath(*rel.parts)
            output.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            with output.open("xb") as target:target.write(data)
            output.chmod(0o600)
            written.add(relative)
    if written!=set(expected) or total!=spec["total"]:raise ValueError("incomplete_tree")
    archive.unlink()
    return stage,size,total,len(written)

def main():
    if os.getenv("RENDER_SERVICE_ID")!=SERVICE:return
    os.umask(0o077)
    if not real_dir(BASE) or not real_dir(ATLAS):return note("HOLD",reason="runtime_path")
    STATE.mkdir(mode=0o700,exist_ok=True)
    if not real_dir(STATE) or STATE.stat().st_uid!=os.geteuid() or STATE.stat().st_mode&0o077:
        return note("HOLD",reason="state_permissions")
    with os.fdopen(os.open(STATE/"lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600),"w") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        raw=regular(Path(__file__).with_name("msw_atlas_held_sources_20261214.json"),250000)
        if blob(raw)!=MANIFEST_PIN:return note("HOLD",reason="manifest_pin")
        manifest=json.loads(raw)
        if manifest.get("schema")!="msw.atlas.held-source-pins.v1":return note("HOLD",reason="manifest_schema")
        specs=manifest["candidates"]
        if len(specs)!=len(EXPECTED) or {s["name"] for s in specs}!=set(EXPECTED):return note("HOLD",reason="manifest_candidates")
        if sum(s["total"] for s in specs)>CAP_TOTAL:return note("HOLD",reason="total_cap")
        for spec in specs:
            if tuple(spec[k] for k in ("repository","revision","prefix","receipt_status"))!=EXPECTED[spec["name"]]:
                return note("HOLD",reason="manifest_source")
            files=spec["files"]
            if len(files)>1600 or len({r[0] for r in files})!=len(files) or sum(r[2] for r in files)!=spec["total"]:
                return note("HOLD",reason="manifest_files")
            for path,digest,length in files:
                relpath(path)
                if not re.fullmatch(r"[a-f0-9]{40}",digest) or type(length) is not int or not 0<=length<=10000000:
                    return note("HOLD",reason="manifest_blob")
        receipts={r["plugin"]:r for r in (json.loads(l) for l in regular(ATLAS/"receipts.jsonl",10000000).decode().splitlines() if l.strip()) if isinstance(r.get("plugin"),str)}
        from tools.plugin_guard import scan_plugin,PLUGIN_SCANNER_VERSION
        av=shutil.which("clamscan")
        for spec in specs:
            name=spec["name"];dest=STATE/name
            if dest.exists():
                if real_dir(dest) and (dest/"review.json").is_file():note("DONE",name=name,reason="existing_review_receipt")
                else:note("HOLD",name=name,reason="existing_path_requires_review")
                continue
            # One attempt per pinned archive strategy after a recorded failure.
            # Preserve successful receipts and never repeatedly fetch a broken archive.
            failure=STATE/(name+("-archive-failure-r2.json" if name=="lithermes" else "-archive-failure-r1.json"))
            if name=="lithermes":
                prior=STATE/(name+"-archive-failure-r1.json")
                if prior.exists():
                    row=json.loads(regular(prior,4096))
                    if row.get("revision")!=spec["revision"] or row.get("failure_code")!="archive_limit":
                        note("HOLD",name=name,reason="unresolved_prior_failure");continue
            if failure.exists():
                if failure.is_symlink():note("HOLD",name=name,reason="failure_receipt_path");continue
                previous=json.loads(regular(failure,4096))
                note("HOLD",name=name,reason="previous_archive_failure",failure_code=previous.get("failure_code","unknown"))
                continue
            r=receipts.get(name,{})
            if r.get("revision")!=spec["revision"] or r.get("status")!=spec["receipt_status"]:
                note("HOLD",name=name,reason="original_receipt_drift");continue
            if shutil.disk_usage(BASE).free<1000000000+(LITHERMES_ARCHIVE_CAP if name=="lithermes" else CAP_ARCHIVE)+spec["total"]:
                note("HOLD",name=name,reason="disk_reserve");continue
            try:
                # The temporary directory is owned exclusively by this routine.
                with tempfile.TemporaryDirectory(prefix=name+"-",dir=STATE) as folder:
                    work=Path(folder)
                    stage,compressed,expanded,count=acquire(spec,work)
                    if stage.resolve()!=stage:raise ValueError("stage_path")
                    result=scan_plugin(stage)
                    findings=[dict(file=f.file,line=f.line,id=f.pattern_id,severity=f.severity) for f in result.findings]
                    evidence={"name":name,"revision":spec["revision"],"files_verified":count,
                      "bytes_verified":expanded,"archive_bytes":compressed,"scanner":PLUGIN_SCANNER_VERSION,
                      "verdict":result.verdict,"findings":findings,"antivirus_available":bool(av),
                      "state":"isolated_source_review","native_enabled":False,"code_executed":False}
                    # Scan entire verified tree; no native plugin imports or scanner override.
                    output=work/"review";output.mkdir(mode=0o700)
                    os.rename(stage,output/"source")
                    with (output/"review.json").open("x") as f:json.dump(evidence,f,sort_keys=True,ensure_ascii=True)
                    if os.path.lexists(dest):raise ValueError("concurrent_destination")
                    os.rename(output,dest)
                    note("SOURCE_VERIFIED",name=name,files=count,bytes=expanded,verdict=result.verdict,findings_count=len(findings),findings=findings[:25],native_enabled=False,antivirus_available=bool(av))
            except Exception as exc:
                codes={"unsafe_file","path","path_component","unexpected_redirect","download_status",
                       "download_budget","archive_limit","archive_entries","archive_root","archive_file_root",
                       "unexpected_archive_entry","nonregular_archive_entry","file_size","expanded_limit",
                       "git_blob_mismatch","incomplete_tree","stage_path","concurrent_destination"}
                code=str(exc) if isinstance(exc,(ValueError,TimeoutError)) and str(exc) in codes else type(exc).__name__
                if not failure.exists():
                    with failure.open("x") as f:json.dump({"name":name,"revision":spec["revision"],"failure_code":code,"native_enabled":False},f,sort_keys=True)
                note("HOLD",name=name,reason=type(exc).__name__,failure_code=code)
        note("COMPLETE",config_changed=False,native_enabled=0,source_only=True)
if __name__=="__main__":
    try:main()
    except Exception as exc:note("STOP",reason=type(exc).__name__)
