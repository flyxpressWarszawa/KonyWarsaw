"""Bounded one-time maintenance of disposable caches on Hermes's existing disk.
Preserves databases, archives, backups, weights, plugins and config. No network.
"""
from __future__ import annotations

from collections import defaultdict
import fcntl
import json
import os
from pathlib import Path
import stat
import time

SERVICE = "srv-dbltdb9srm7s73ec0v00"
VOLUME = Path("/var/data")
BASE = VOLUME / "msw-hermes"
VERSION = "20261214-r1"
REPORT = BASE / ("disk-housekeeping-" + VERSION + ".json")
LOCK = BASE / ("disk-housekeeping-" + VERSION + ".lock")
SCANNED_LIMIT = 250000
SECONDS_LIMIT = 22
MAX_REMOVED_BYTES = 500 * 1024 * 1024
MAX_REMOVED_FILES = 40000
MIN_AGE_SECONDS = 3 * 24 * 3600


def _space(path):
    info = os.statvfs(path)
    return {
        "total_bytes": info.f_blocks * info.f_frsize,
        "available_bytes": info.f_bavail * info.f_frsize,
        "used_bytes": (info.f_blocks - info.f_bfree) * info.f_frsize,
    }


def _source_ok(volume: Path, base: Path) -> bool:
    if str(volume) != "/var/data" or str(base) != "/var/data/msw-hermes":
        return False
    try:
        a, b = volume.lstat(), base.lstat()
        return (
            stat.S_ISDIR(a.st_mode) and stat.S_ISDIR(b.st_mode)
            and a.st_dev == b.st_dev and b.st_uid == os.geteuid()
            and volume.resolve() == volume and base.resolve() == base
        )
    except OSError:
        return False


def _cache_file(relative: tuple[str, ...]) -> bool:
    if not relative or relative[0] != "msw-hermes":
        return False
    folders = relative[:-1]
    tail = relative[-1]
    if tail in ("", ".", ".."):
        return False
    if tail.endswith(".pyc") and "__pycache__" in folders:
        return True
    if any(c in folders for c in (".pytest_cache", ".mypy_cache", ".ruff_cache")):
        return True
    if "pip" in folders and ".cache" in folders:
        return True
    return False


def _scan(base: Path, *, now: float):
    deadline = time.monotonic() + SECONDS_LIMIT
    device = base.lstat().st_dev
    stack = [(base, ("msw-hermes",))]
    count, group_bytes, possible = 0, defaultdict(int), []
    errors, timed_out = 0, False
    while stack:
        if count >= SCANNED_LIMIT or time.monotonic() >= deadline:
            timed_out = True
            break
        directory, prefix = stack.pop()
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    count += 1
                    if count >= SCANNED_LIMIT or time.monotonic() >= deadline:
                        timed_out = True
                        break
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except OSError:
                        errors += 1
                        continue
                    if info.st_dev != device or stat.S_ISLNK(info.st_mode):
                        continue
                    relative = prefix + (entry.name,)
                    if stat.S_ISDIR(info.st_mode):
                        stack.append((Path(entry.path), relative))
                    elif stat.S_ISREG(info.st_mode):
                        group_bytes["/".join(relative[:2])] += info.st_blocks * 512
                        if (
                            info.st_nlink == 1
                            and info.st_size <= 100 * 1024 * 1024
                            and now - info.st_mtime >= MIN_AGE_SECONDS
                            and _cache_file(relative)
                        ):
                            possible.append(
                                (Path(entry.path), info.st_size, info.st_dev, info.st_ino, info.st_mtime)
                            )
                if timed_out:
                    break
        except OSError:
            errors += 1
    return {
        "entries_scanned": count,
        "incomplete": timed_out,
        "errors": errors,
        "largest_groups": [
            {"relative": group, "allocated_bytes": size}
            for group, size in sorted(group_bytes.items(), key=lambda x: -x[1])[:16]
        ],
        "eligible_cache_files": len(possible),
        "eligible_cache_bytes": sum(item[1] for item in possible),
    }, possible


def run_once(*, emit=print):
    service_id = os.environ.get("RENDER_SERVICE_ID")
    # The Hermes subprocess may have a sanitized environment. The exact
    # private volume path, ownership and device below remain mandatory.
    if service_id and service_id != SERVICE:
        return {"state": "not_render_hermes"}
    if not _source_ok(VOLUME, BASE):
        return {"state": "invalid_volume_or_owner"}
    fd = os.open(LOCK, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {"state": "other_process_running"}
        if REPORT.exists():
            return {"state": "already_completed", "report": REPORT.name}
        before = _space(VOLUME)
        started = time.monotonic()
        inventory, files = _scan(BASE, now=time.time())
        removed, bytes_removed, failures = 0, 0, 0
        for path, size, dev, ino, mtime in files:
            if removed >= MAX_REMOVED_FILES or bytes_removed + size > MAX_REMOVED_BYTES:
                break
            try:
                parent = path.parent
                if any(
                    piece.is_symlink()
                    for piece in (parent, *parent.parents)
                    if piece == BASE or BASE in piece.parents
                ):
                    failures += 1
                    continue
                check = path.stat(follow_symlinks=False)
                if (
                    not stat.S_ISREG(check.st_mode) or check.st_dev != dev
                    or check.st_ino != ino or check.st_nlink != 1
                    or check.st_mtime != mtime or check.st_uid != os.geteuid()
                    or time.time() - check.st_mtime < MIN_AGE_SECONDS
                ):
                    failures += 1
                    continue
                path.unlink()
                removed += 1
                bytes_removed += size
            except OSError:
                failures += 1
        after = _space(VOLUME)
        report = {
            "schema": "msw.render.disk.housekeeping.v1",
            "version": VERSION,
            "state": "completed",
            "scope": "/var/data/msw-hermes",
            "duration_ms": int((time.monotonic() - started) * 1000),
            "before": before,
            "after": after,
            "inventory": inventory,
            "deleted_cache_files": removed,
            "deleted_logical_bytes": bytes_removed,
            "available_delta_bytes": after["available_bytes"] - before["available_bytes"],
            "delete_failures": failures,
            "deleted_persistent_data": False,
            "modified_configuration": False,
            "backup_archive_deleted": False,
        }
        raw = json.dumps(report, ensure_ascii=False, separators=(",", ":"))
        temp = BASE / ("." + REPORT.name + ".tmp-" + str(os.getpid()))
        try:
            with temp.open("x", encoding="utf-8") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            temp.replace(REPORT)
        finally:
            temp.unlink(missing_ok=True)
        emit(json.dumps({"msw_disk_housekeeping": report}, ensure_ascii=False), flush=True)
        return report
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
