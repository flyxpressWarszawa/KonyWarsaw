"""One-off conservative maintenance of a signed, expired Hermes cache.

Target: cache/archive-v0 and exact duplicate files from an obsolete install stage.
Never deletes a live release, model, database, backup or unique stage file.
Does not expand privileges, execute retrieved code or contact a remote service.
"""
from __future__ import annotations
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import time

SERVICE = "srv-dbltdb9srm7s73ec0v00"
BASE = Path("/var/data/msw-hermes")
VOLUME = Path("/var/data")
CACHE = BASE / "cache/archive-v0"
TAG = BASE / "cache/CACHEDIR.TAG"
OLD_STAGE = BASE / "stage-merge07-20261112-cpt2"
KEEP_STAGE = BASE / "stage-merge07-20261112-cpt3"
LOCK = BASE / "disk-cleanup-r6.lock"
REPORT = BASE / "disk-cleanup-r6-20261214.json"
SIGNATURE = b"Signature: 8a477f597d28d172789f06886806bc55"
AGE_SECONDS = 35 * 86400
STAGE_AGE_SECONDS = 30 * 86400
MAX_FILE = 80 * 1024**2
MAX_FILES = 12000
MAX_DELETE_BYTES = 192 * 1024**2
MAX_STAGE_HASH = 24 * 1024**2
TIME_LIMIT = 25
PROTECTED = (".sqlite", ".db", ".gguf", ".safetensors", "checkpoint",
             "config", "secret", "token", "credential", "key", "receipt",
             "backup", "snapshot", "model", "weight", "journal", "restore")


def disk():
    fs = os.statvfs(VOLUME)
    return {"free_bytes": fs.f_bavail * fs.f_frsize,
            "used_bytes": (fs.f_blocks - fs.f_bfree) * fs.f_frsize}


def directory_ok(p, dev, owner):
    try:
        s = p.lstat()
        return (stat.S_ISDIR(s.st_mode) and not p.is_symlink()
                and p.resolve() == p and s.st_dev == dev
                and (not owner or s.st_uid == os.geteuid()))
    except OSError:
        return False


def protected(name):
    low = name.lower()
    return any(s in low for s in PROTECTED)


def files_under(root, dev, deadline, max_entries):
    stack = [root]
    files, dirs = [], []
    total, errors, incomplete = 0, 0, False
    while stack:
        if total >= max_entries or time.monotonic() >= deadline:
            incomplete = True
            break
        folder = stack.pop()
        dirs.append(folder)
        try:
            with os.scandir(folder) as it:
                for e in it:
                    total += 1
                    if total >= max_entries or time.monotonic() >= deadline:
                        incomplete = True
                        break
                    try:
                        s = e.stat(follow_symlinks=False)
                    except OSError:
                        errors += 1
                        continue
                    if s.st_dev != dev or stat.S_ISLNK(s.st_mode):
                        errors += 1
                        continue
                    if stat.S_ISDIR(s.st_mode):
                        stack.append(Path(e.path))
                    elif stat.S_ISREG(s.st_mode):
                        files.append((Path(e.path), s))
                    else:
                        errors += 1
                if incomplete:
                    break
        except OSError:
            errors += 1
    return files, dirs, total, errors, incomplete


def digest(path, limit):
    try:
        if path.stat(follow_symlinks=False).st_size > limit:
            return None
        h = hashlib.sha256()
        with path.open("rb") as f:
            while b := f.read(256 * 1024):
                h.update(b)
        return h.digest()
    except OSError:
        return None


def still_same(path, s):
    try:
        current = path.stat(follow_symlinks=False)
        return (stat.S_ISREG(current.st_mode) and current.st_dev == s.st_dev
                and current.st_ino == s.st_ino and current.st_size == s.st_size
                and current.st_mtime_ns == s.st_mtime_ns
                and current.st_uid == os.geteuid()
                and current.st_nlink == s.st_nlink)
    except OSError:
        return False


def parents_safe(path, root, dev):
    cur = path.parent
    while True:
        if not directory_ok(cur, dev, owner=(cur != VOLUME)):
            return False
        if cur == root:
            return True
        if root not in cur.parents:
            return False
        cur = cur.parent


def run_once(*, emit=print):
    if os.environ.get("RENDER_SERVICE_ID") != SERVICE:
        return {"state": "wrong_service"}
    try:
        dev = BASE.lstat().st_dev
    except OSError:
        return {"state": "no_volume"}
    if not directory_ok(VOLUME, dev, False) or not directory_ok(BASE, dev, True):
        return {"state": "invalid_volume"}
    fd = os.open(LOCK, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {"state": "already_running"}
        if REPORT.exists():
            return {"state": "already_completed", "receipt": REPORT.name}
        deadline = time.monotonic() + TIME_LIMIT
        now = time.time()
        before = disk()
        cache = {"state": "not_checked", "scanned": 0, "deleted": 0,
                 "deleted_unique_bytes": 0, "hardlinks_removed": 0}
        stage = {"state": "not_checked", "scanned": 0, "exact_matches_removed": 0}
        total_deleted = 0
        total_bytes = 0
        failures = 0
        # The CACHEDIR.TAG format declares this specific old tree disposable.
        if (directory_ok(BASE / "cache", dev, True)
                and directory_ok(CACHE, dev, True)
                and TAG.is_file() and not TAG.is_symlink()):
            try:
                signature_ok = SIGNATURE in TAG.read_bytes()[:150]
                config = BASE / "home/config.yaml"
                conf_stat = config.stat(follow_symlinks=False)
                config_ok = (stat.S_ISREG(conf_stat.st_mode)
                             and conf_stat.st_size <= 2 * 1024**2
                             and b"archive-v0" not in config.read_bytes())
                env_ok = not any("archive-v0" in val for val in os.environ.values())
            except OSError:
                signature_ok = config_ok = env_ok = False
            if signature_ok and config_ok and env_ok:
                records, dirs, total, errors, incomplete = files_under(
                    CACHE, dev, deadline, MAX_FILES)
                cache.update(scanned=total, scan_errors=errors, incomplete=incomplete)
                # Refuse destructive work if the inventory is incomplete.
                if incomplete or errors:
                    cache["state"] = "incomplete_or_special_entries"
                else:
                    cache["state"] = "checked"
                    for file, s in records:
                        if time.monotonic() >= deadline or total_deleted >= MAX_FILES:
                            break
                        if (s.st_size > MAX_FILE or total_bytes+s.st_size > MAX_DELETE_BYTES
                                or s.st_uid != os.geteuid() or s.st_nlink < 1
                                or now-s.st_mtime < AGE_SECONDS
                                or protected(file.name) or not parents_safe(file, CACHE, dev)):
                            continue
                        try:
                            if not still_same(file, s):
                                continue
                            file.unlink()
                            total_deleted += 1
                            total_bytes += s.st_size
                            cache["deleted"] += 1
                            if s.st_nlink > 1:
                                cache["hardlinks_removed"] += 1
                            else:
                                cache["deleted_unique_bytes"] += s.st_size
                        except OSError:
                            failures += 1
            else:
                cache["state"] = "required_guard_failed"
        else:
            cache["state"] = "cache_not_confirmed"

        # Stage files: delete only if identical bytes exist in the retained
        # newer stage at the same relative path. Unique originals stay.
        if (directory_ok(OLD_STAGE, dev, True)
                and directory_ok(KEEP_STAGE, dev, True)
                and time.monotonic() < deadline):
            try:
                conf = (BASE / "home/config.yaml").read_bytes()
                referred = OLD_STAGE.name.encode() in conf
            except OSError:
                referred = True
            if referred:
                stage["state"] = "referenced_by_config"
            else:
                records, dirs, total, errors, incomplete = files_under(
                    OLD_STAGE, dev, deadline, 2000)
                stage.update(scanned=total, errors=errors, incomplete=incomplete)
                if incomplete or errors:
                    stage["state"] = "incomplete"
                else:
                    stage["state"] = "checked"
                    for file, s in records:
                        if time.monotonic() >= deadline:
                            break
                        if (s.st_size > MAX_FILE or s.st_size > MAX_STAGE_HASH
                                or now-s.st_mtime < STAGE_AGE_SECONDS
                                or s.st_uid != os.geteuid() or s.st_nlink != 1
                                or protected(file.name) or not parents_safe(file, OLD_STAGE, dev)
                                or total_bytes+s.st_size > MAX_DELETE_BYTES):
                            continue
                        dest = KEEP_STAGE / file.relative_to(OLD_STAGE)
                        try:
                            ds = dest.stat(follow_symlinks=False)
                            if (not stat.S_ISREG(ds.st_mode)
                                    or ds.st_dev != dev or ds.st_uid != os.geteuid()
                                    or ds.st_size != s.st_size or ds.st_nlink != 1
                                    or not parents_safe(dest, KEEP_STAGE, dev)):
                                continue
                            h1 = digest(file, MAX_STAGE_HASH)
                            if h1 is None or h1 != digest(dest, MAX_STAGE_HASH):
                                continue
                            if still_same(file, s) and still_same(dest, ds):
                                file.unlink()
                                stage["exact_matches_removed"] += 1
                                total_deleted += 1
                                total_bytes += s.st_size
                        except OSError:
                            failures += 1
        else:
            stage["state"] = "stage_not_confirmed"

        after = disk()
        report = {"schema": "msw.hermes.disk.cleanup.r6",
                  "state": "completed", "before": before, "after": after,
                  "available_delta_bytes": after["free_bytes"]-before["free_bytes"],
                  "cache": cache, "stage": stage,
                  "files_removed": total_deleted,
                  "logical_bytes_unlinked": total_bytes,
                  "errors": failures, "models_deleted": False,
                  "backups_deleted": False, "releases_deleted": False,
                  "active_home_changed": False}
        tmp = BASE / ("." + REPORT.name + ".tmp-" + str(os.getpid()))
        try:
            with tmp.open("x", encoding="utf-8") as f:
                json.dump(report, f, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            tmp.replace(REPORT)
        finally:
            tmp.unlink(missing_ok=True)
        emit(json.dumps({"msw_disk_cleanup_r6": report}, ensure_ascii=False), flush=True)
        return report
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
