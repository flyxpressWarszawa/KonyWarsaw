"""One-off safe unlink of obsolete cache paths hardlinked to retained Hermes home files.

Does not remove backups, releases, unique files or active-home content.
"""
from __future__ import annotations
import fcntl
import json
import os
from pathlib import Path
import stat
import time

SERVICE='srv-dbltdb9srm7s73ec0v00'
VOLUME=Path('/var/data')
BASE=VOLUME/'msw-hermes'
HOME=BASE/'home'
CACHE=BASE/'cache/archive-v0'
REPORT=BASE/'disk-cache-links-20261214-r5.json'
LOCK=BASE/'disk-cache-links-20261214-r5.lock'
AGE=30*86400
TIMEOUT=23
MAX_ENTRIES=300000
MAX_REMOVALS=10000

def space(path):
    z=os.statvfs(path)
    return z.f_bavail*z.f_frsize

def safe_dir(path,dev,owner=False):
    try:
        st=path.lstat()
        return (stat.S_ISDIR(st.st_mode) and not path.is_symlink()
                and st.st_dev==dev and path.resolve()==path
                and (not owner or st.st_uid==os.geteuid()))
    except OSError:return False

def collect(root,dev,deadline,limit):
    stack=[root]
    scanned=0
    files=[]
    while stack and scanned<limit and time.monotonic()<deadline:
        d=stack.pop()
        try:
            with os.scandir(d) as entries:
                for e in entries:
                    scanned+=1
                    if scanned>=limit or time.monotonic()>=deadline:
                        break
                    try:st=e.stat(follow_symlinks=False)
                    except OSError:continue
                    if st.st_dev!=dev or stat.S_ISLNK(st.st_mode):continue
                    if stat.S_ISDIR(st.st_mode):stack.append(Path(e.path))
                    elif stat.S_ISREG(st.st_mode) and st.st_nlink>=2:
                        files.append((Path(e.path),st))
        except OSError:pass
    return files,scanned,bool(stack or scanned>=limit or time.monotonic()>=deadline)

def same(st,path):
    try:
        x=path.stat(follow_symlinks=False)
        return (stat.S_ISREG(x.st_mode) and x.st_dev==st.st_dev and x.st_ino==st.st_ino
                and x.st_size==st.st_size and x.st_mtime_ns==st.st_mtime_ns
                and x.st_uid==os.geteuid() and x.st_nlink>=2)
    except OSError:return False

def run_once(*,emit=print):
    if os.getenv('RENDER_SERVICE_ID')!=SERVICE:return {'state':'wrong_service'}
    try:dev=BASE.lstat().st_dev
    except OSError:return {'state':'missing_base'}
    if not all(safe_dir(d,dev,owner=d!=VOLUME) for d in (VOLUME,BASE,HOME,CACHE,BASE/'cache')):
        return {'state':'invalid_paths'}
    if not (BASE/'cache/CACHEDIR.TAG').is_file():return {'state':'not_cache'}
    if b'Signature: 8a477f597d28d172789f06886806bc55' not in (BASE/'cache/CACHEDIR.TAG').read_bytes()[:120]:
        return {'state':'not_cache'}
    config=HOME/'config.yaml'
    try:
        c=config.stat(follow_symlinks=False)
        if not stat.S_ISREG(c.st_mode) or c.st_size>2*1024**2 or b'archive-v0' in config.read_bytes():
            return {'state':'config_references_cache'}
    except OSError:return {'state':'config_unreadable'}
    fd=os.open(LOCK,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return {'state':'busy'}
        if REPORT.exists():return {'state':'already_completed','receipt':REPORT.name}
        start=time.monotonic()
        deadline=start+TIMEOUT
        before=space(VOLUME)
        kept,home_count,partial_home=collect(HOME,dev,deadline,MAX_ENTRIES)
        # Only a kept file in the real current home can prove redundancy.
        original={(st.st_dev,st.st_ino):p for p,st in kept}
        stale,cache_count,partial_cache=collect(CACHE,dev,deadline,MAX_ENTRIES)
        matching=removed=failed=0
        for path,st in stale:
            if removed>=MAX_REMOVALS or time.monotonic()>=deadline:break
            dest=original.get((st.st_dev,st.st_ino))
            if not dest or time.time()-st.st_mtime<AGE:continue
            matching+=1
            try:
                if same(st,path) and same(st,dest) and path!=dest:
                    path.unlink()
                    removed+=1
            except OSError:failed+=1
        after=space(VOLUME)
        report={'schema':'msw.render.disk.cache-link-dedup.v1','state':'completed',
                'home_hardlinks_indexed':len(kept),'home_entries_scanned':home_count,
                'home_scan_incomplete':partial_home,'cache_hardlinks_seen':len(stale),
                'cache_entries_scanned':cache_count,'cache_scan_incomplete':partial_cache,
                'cache_links_matching_active_home':matching,
                'cache_hardlinks_unlinked':removed,'unlink_failures':failed,
                'available_before_bytes':before,'available_after_bytes':after,
                'available_delta_bytes':after-before,'duration_ms':int((time.monotonic()-start)*1000),
                'persistent_data_deleted':False,'backup_files_deleted':False,
                'active_home_or_release_modified':False}
        tmp=BASE/('.'+REPORT.name+'.tmp-'+str(os.getpid()))
        try:
            with tmp.open('x') as out:
                json.dump(report,out)
                out.flush();os.fsync(out.fileno())
            tmp.replace(REPORT)
        finally:tmp.unlink(missing_ok=True)
        emit(json.dumps({'msw_cache_hardlink_dedup':report},ensure_ascii=False),flush=True)
        return report
    finally:fcntl.flock(fd,fcntl.LOCK_UN);os.close(fd)
