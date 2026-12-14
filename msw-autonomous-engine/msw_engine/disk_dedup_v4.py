"""Remove only proven old replicas in the Hermes scratch cache or stage.

Physical release, configs, backups and recovery archives remain intact.
No network, no recursive delete, no symlink traversal, one-time receipt.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import time

SERVICE='srv-dbltdb9srm7s73ec0v00'
BASE=Path('/var/data/msw-hermes')
VOLUME=Path('/var/data')
REPORT=BASE/'disk-dedup-20261214-r4.json'
LOCK=BASE/'disk-dedup-20261214-r4.lock'
ACTIVE=BASE/'releases/v0.23.0-2bd378ed1b8d'
CACHED=BASE/'cache/archive-v0'
CLONE=BASE/'stage-merge07-20261112-cpt2'
KEPT=BASE/'stage-merge07-20261112-cpt3'
MIN_AGE=21*86400
TIMEOUT=24
LIMIT=50000
MAX_HASH=64*1024**2

def stats(path):
    z=os.statvfs(path)
    return {'free_bytes':z.f_bavail*z.f_frsize,'used_bytes':(z.f_blocks-z.f_bfree)*z.f_frsize}

def valid(path, dev):
    try:
        st=path.lstat()
        return stat.S_ISDIR(st.st_mode) and not path.is_symlink() and st.st_dev==dev and st.st_uid==os.geteuid() and path.resolve()==path
    except OSError:
        return False

def walk(root, dev, deadline, *, strict=True):
    stack=[root]
    seen=0
    files=[]
    while stack and time.monotonic()<deadline and seen<LIMIT:
        directory=stack.pop()
        with os.scandir(directory) as entries:
            for e in entries:
                seen+=1
                if seen>=LIMIT or time.monotonic()>=deadline:
                    return None
                st=e.stat(follow_symlinks=False)
                if st.st_dev!=dev or stat.S_ISLNK(st.st_mode):
                    if strict:return None
                    continue
                if stat.S_ISDIR(st.st_mode):
                    stack.append(Path(e.path))
                elif stat.S_ISREG(st.st_mode):
                    files.append((Path(e.path),st))
                else:
                    return None
    if stack:return None
    return files

def hash_file(path, size):
    if size>MAX_HASH:return None
    h=hashlib.sha256()
    try:
        with path.open('rb') as f:
            while (chunk:=f.read(262144)):
                h.update(chunk)
    except OSError:return None
    return h.digest()

def referenced(marker):
    config=BASE/'home/config.yaml'
    try:
        st=config.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_size>2*1024**2:
            return True
        return marker.encode() in config.read_bytes()
    except OSError:return True

def same(st,path):
    try:
        cur=path.stat(follow_symlinks=False)
        return (stat.S_ISREG(cur.st_mode) and cur.st_dev==st.st_dev and cur.st_ino==st.st_ino
                and cur.st_mtime_ns==st.st_mtime_ns and cur.st_size==st.st_size
                and cur.st_uid==os.geteuid())
    except OSError:return False

def run_once(*, emit=print):
    if os.getenv('RENDER_SERVICE_ID') != SERVICE:
        return {'state':'wrong_service'}
    if not BASE.is_dir() or BASE.is_symlink() or BASE.resolve()!=BASE:
        return {'state':'wrong_volume'}
    device=BASE.lstat().st_dev
    root_stat=VOLUME.lstat()
    if (not valid(BASE,device) or not stat.S_ISDIR(root_stat.st_mode)
            or VOLUME.is_symlink() or root_stat.st_dev!=device
            or VOLUME.resolve()!=VOLUME):
        return {'state':'wrong_volume'}
    fd=os.open(LOCK,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return {'state':'busy'}
        if REPORT.exists():return {'state':'already_completed','receipt':REPORT.name}
        before=stats(VOLUME)
        deadline=time.monotonic()+TIMEOUT
        now=time.time()
        mirrored=0
        removed_stage_files=0
        removed_cache_links=0
        errors=0
        skipped={}
        # An older staging tree is discarded ONLY if every file is a byte-for-
        # byte subset of the newer tree and no active config points to it.
        if all(valid(p,device) for p in (CLONE,KEPT)) and not referenced(CLONE.name):
            old=walk(CLONE,device,deadline)
            if old is not None and old and len(old)<1000 and all(now-st.st_mtime>MIN_AGE for p,st in old):
                verified=[]
                for p,st in old:
                    twin=KEPT/p.relative_to(CLONE)
                    try:twin_st=twin.stat(follow_symlinks=False)
                    except OSError:break
                    if (not stat.S_ISREG(twin_st.st_mode) or twin_st.st_size!=st.st_size
                            or twin_st.st_dev!=device or twin_st.st_nlink!=1
                            or hash_file(p,st.st_size) != hash_file(twin,st.st_size)
                            or hash_file(p,st.st_size) is None):break
                    verified.append((p,st,twin,twin_st))
                if len(verified)==len(old):
                    mirrored=len(verified)
                    for p,st,twin,tst in verified:
                        if time.monotonic()>=deadline:break
                        try:
                            if same(st,p) and same(tst,twin) and hash_file(p,st.st_size)==hash_file(twin,st.st_size):
                                p.unlink()
                                removed_stage_files+=1
                        except OSError:errors+=1
                else:skipped['stage']='not_exact_mirror'
            else:skipped['stage']='age_or_scan_failed'
        else:skipped['stage']='in_use_or_missing'
        # Cache entries are only unlinked when the *same inode* exists under
        # the currently installed release. Unlinking the cache name cannot
        # delete release content and is never a substitute for a backup.
        if (all(valid(p,device) for p in (ACTIVE,CACHED,BASE/'cache'))
                and not referenced('archive-v0')):
            tag=BASE/'cache/CACHEDIR.TAG'
            try:marker=tag.read_bytes()[:120]
            except OSError:marker=b''
            if b'Signature: 8a477f597d28d172789f06886806bc55' in marker:
                live=walk(ACTIVE,device,deadline,strict=False)
                cached=walk(CACHED,device,deadline,strict=False)
                if live is not None and cached is not None:
                    reference={(s.st_dev,s.st_ino):p for p,s in live if s.st_nlink>=2}
                    for p,st in cached:
                        if time.monotonic()>=deadline:break
                        counterpart=reference.get((st.st_dev,st.st_ino))
                        if (not counterpart or st.st_nlink<2 or now-st.st_mtime<MIN_AGE):continue
                        try:
                            if same(st,p) and same(st,counterpart) and p!=counterpart:
                                p.unlink()
                                removed_cache_links+=1
                        except OSError:errors+=1
                else:skipped['cache']='scan_failed'
            else:skipped['cache']='cache_marker_missing'
        else:skipped['cache']='in_use_or_missing'
        after=stats(VOLUME)
        report={'schema':'msw.render.disk.verified-dedup.v1','state':'completed',
                'before':before,'after':after,'available_delta_bytes':after['free_bytes']-before['free_bytes'],
                'staging_mirror_verified_files':mirrored,'deleted_redundant_stage_files':removed_stage_files,
                'deleted_release_hardlink_copies_from_cache':removed_cache_links,'failures':errors,
                'skipped':skipped,'releases_deleted':False,'backups_deleted':False,
                'config_or_model_modified':False}
        tmp=BASE/('.'+REPORT.name+'.tmp-'+str(os.getpid()))
        try:
            with tmp.open('x') as out:
                json.dump(report,out)
                out.flush();os.fsync(out.fileno())
            tmp.replace(REPORT)
        finally:tmp.unlink(missing_ok=True)
        emit(json.dumps({'msw_disk_verified_dedup':report},ensure_ascii=False),flush=True)
        return report
    finally:
        fcntl.flock(fd,fcntl.LOCK_UN);os.close(fd)
