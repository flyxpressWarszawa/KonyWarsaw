"""One-off, bounded old-copy audit and removal of provably disposable files.

Never deletes persistent backups, release archives, model files, working trees,
configurations or receipts. Logs aggregated metadata only. No network.
"""
from __future__ import annotations

from collections import defaultdict
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import time

SERVICE = 'srv-dbltdb9srm7s73ec0v00'
VOLUME = Path('/var/data')
BASE = VOLUME / 'msw-hermes'
VERSION = '20261214-r2'
REPORT = BASE / ('disk-housekeeping-' + VERSION + '.json')
LOCK = BASE / ('disk-housekeeping-' + VERSION + '.lock')
SECONDS_LIMIT = 25
FILE_LIMIT = 200000
PER_ROOT_LIMIT = 55000
HASH_BUDGET = 320 * 1024**2
DELETE_BUDGET = 256 * 1024**2
MIN_AGE = 7 * 86400
TEMP_AGE = 14 * 86400
MAX_FILE = 64 * 1024**2
SUFFIXES = ('.tmp', '.part', '.download', '.temp')
BACKUP_SUFFIXES = ('.bak', '.backup', '.old', '.orig', '.copy')
AUDIT_FOLDERS = ('claim-recovery-backups', 'native-recovery', 'releases',
                 'repair09', 'stage-merge07-20261112-cpt2',
                 'stage-merge07-20261112-cpt3', 'atlas-20261214-a2')
SCRATCH_FOLDERS = ('cache', 'tmp', 'temp', 'home/.cache/pip',
                   'home/.cache/uv', 'home/tmp')
PROTECTED_NAMES = ('config', '.env', 'secret', 'token', 'credential', 'key',
                   'receipt', 'sqlite', 'journal', 'snapshot', 'model', 'weight',
                   'restore', 'backup', 'database', '.db', '.gguf')


def _space(path):
    info = os.statvfs(path)
    return {'total_bytes': info.f_blocks * info.f_frsize,
            'available_bytes': info.f_bavail * info.f_frsize,
            'used_bytes': (info.f_blocks - info.f_bfree) * info.f_frsize}


def _valid_base(volume, base):
    try:
        v, b = volume.lstat(), base.lstat()
        return (stat.S_ISDIR(v.st_mode) and stat.S_ISDIR(b.st_mode)
                and not volume.is_symlink() and not base.is_symlink()
                and v.st_dev == b.st_dev and b.st_uid == os.geteuid()
                and volume.resolve() == volume and base.resolve() == base)
    except OSError:
        return False


def _candidates(root, device, deadline):
    """Never traverse symbolic links, mounts, sockets or special files."""
    stack = [root]
    scanned = 0
    while stack and scanned < PER_ROOT_LIMIT and time.monotonic() < deadline:
        folder = stack.pop()
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    if time.monotonic() >= deadline or scanned >= PER_ROOT_LIMIT:
                        break
                    scanned += 1
                    try:
                        st = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if st.st_dev != device or stat.S_ISLNK(st.st_mode):
                        continue
                    if stat.S_ISDIR(st.st_mode):
                        stack.append(Path(entry.path))
                    elif stat.S_ISREG(st.st_mode) and st.st_nlink == 1:
                        yield Path(entry.path), st
        except OSError:
            pass


def _protected(file):
    return any(s in file.name.lower() for s in PROTECTED_NAMES)


def _fingerprint(path, size):
    if size > MAX_FILE:
        return None
    h = hashlib.sha256()
    try:
        with path.open('rb') as f:
            while (chunk := f.read(256 * 1024)):
                h.update(chunk)
    except OSError:
        return None
    return h.digest()


def _safe_for_delete(path, root, st, now, suffix, *, age):
    if not path.name.lower().endswith(suffix) or _protected(path):
        return False
    if st.st_size > MAX_FILE or now - st.st_mtime < age:
        return False
    if st.st_uid != os.geteuid() or st.st_dev != root.lstat().st_dev:
        return False
    # Walk all components to prevent traversing a renamed symlink.
    cur = path.parent
    while cur != root:
        if cur.is_symlink() or root not in cur.parents:
            return False
        cur = cur.parent
    return not root.is_symlink()


def run_once(*, emit=print):
    if os.environ.get('RENDER_SERVICE_ID') != SERVICE:
        return {'state': 'wrong_service'}
    if not _valid_base(VOLUME, BASE):
        return {'state': 'invalid_volume_or_owner'}
    fd = os.open(LOCK, os.O_CREAT | os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {'state': 'other_process_running'}
        if REPORT.exists():
            return {'state': 'already_completed', 'report': REPORT.name}
        before = _space(VOLUME)
        deadline, now = time.monotonic() + SECONDS_LIMIT, time.time()
        audited, old_looking, total_scanned = {}, [], 0
        scratch_count, deleted_count, deleted_bytes, failures = 0, 0, 0, 0
        # First pass: inventory old archive and backup directories, read-only.
        for folder in AUDIT_FOLDERS:
            path = BASE / folder
            if not path.is_dir() or path.is_symlink() or time.monotonic() >= deadline:
                continue
            n, size, stale, backups = 0, 0, 0, 0
            for file, st in _candidates(path, BASE.lstat().st_dev, deadline):
                n += 1
                size += st.st_blocks * 512
                if now - st.st_mtime >= MIN_AGE:
                    stale += 1
                if file.name.lower().endswith(('.tar', '.tar.gz', '.tgz', '.zip', '.bak', '.backup', '.old', '.orig', '.copy')):
                    backups += 1
                    if st.st_size <= MAX_FILE and now - st.st_mtime >= MIN_AGE:
                        old_looking.append((folder, file, st.st_size))
            total_scanned += n
            audited[folder] = {'files_scanned': n, 'allocated_bytes_scanned': size,
                               'older_than_7d': stale, 'backup_like_files': backups,
                               'changed': False}
        # Second pass: only transient scratch paths; remove old partials and
        # checksum-identical .bak/.old copies of an existing local canonical.
        for folder in SCRATCH_FOLDERS:
            path = BASE / folder
            if not path.is_dir() or path.is_symlink() or time.monotonic() >= deadline:
                continue
            for file, st in _candidates(path, BASE.lstat().st_dev, deadline):
                scratch_count += 1
                if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                    continue
                if deleted_bytes >= DELETE_BUDGET:
                    continue
                lower = file.name.lower()
                is_temp = next((s for s in SUFFIXES if lower.endswith(s)), None)
                is_copy = next((s for s in BACKUP_SUFFIXES if lower.endswith(s)), None)
                if is_temp and _safe_for_delete(file, path, st, now, is_temp, age=TEMP_AGE):
                    should_remove = True
                elif is_copy and _safe_for_delete(file, path, st, now, is_copy, age=MIN_AGE):
                    canonical = file.with_name(file.name[:-len(is_copy)])
                    try:
                        original = canonical.stat(follow_symlinks=False)
                        should_remove = (stat.S_ISREG(original.st_mode)
                                         and original.st_dev == st.st_dev
                                         and original.st_nlink == 1
                                         and original.st_size == st.st_size
                                         and (digest := _fingerprint(file, st.st_size)) is not None
                                         and digest == _fingerprint(canonical, st.st_size))
                    except OSError:
                        should_remove = False
                else:
                    should_remove = False
                if not should_remove or deleted_bytes + st.st_size > DELETE_BUDGET:
                    continue
                try:
                    latest = file.stat(follow_symlinks=False)
                    if (not stat.S_ISREG(latest.st_mode) or latest.st_ino != st.st_ino
                            or latest.st_dev != st.st_dev or latest.st_size != st.st_size
                            or latest.st_mtime_ns != st.st_mtime_ns or latest.st_nlink != 1
                            or not _safe_for_delete(file, path, latest, time.time(), is_temp or is_copy,
                                                    age=TEMP_AGE if is_temp else MIN_AGE)):
                        failures += 1
                        continue
                    file.unlink()
                    deleted_count += 1
                    deleted_bytes += latest.st_size
                except OSError:
                    failures += 1
        # Duplicate archives are only INVENTORIED, not assumed unused. A
        # recovery procedure may reference a specific filename or revision.
        groups = defaultdict(list)
        for folder, path, size in old_looking:
            if size > 0:
                groups[size].append((folder, path))
        duplicate_groups, duplicate_items, hashed_bytes = 0, 0, 0
        for size, entries in groups.items():
            if len(entries) < 2 or hashed_bytes + size * len(entries) > HASH_BUDGET:
                continue
            hashes = defaultdict(list)
            for folder, path in entries:
                if time.monotonic() >= deadline:
                    break
                digest = _fingerprint(path, size)
                hashed_bytes += size
                if digest is not None:
                    hashes[digest].append(folder)
            for same in hashes.values():
                if len(same) > 1:
                    duplicate_groups += 1
                    duplicate_items += len(same) - 1
        after = _space(VOLUME)
        report = {
            'schema': 'msw.render.disk.housekeeping.v2',
            'state': 'completed', 'version': VERSION,
            'scope': '/var/data/msw-hermes',
            'before': before, 'after': after,
            'available_delta_bytes': after['available_bytes'] - before['available_bytes'],
            'items_scanned': total_scanned, 'scan_limit_reached': total_scanned >= FILE_LIMIT,
            'audit': audited, 'backup_like_candidates': len(old_looking),
            'duplicate_archive_groups_readonly': duplicate_groups,
            'redundant_archive_items_readonly': duplicate_items,
            'hash_checked_bytes': hashed_bytes,
            'scratch_files_scanned': scratch_count,
            'deleted_expired_scratch_or_verified_copies': deleted_count,
            'deleted_logical_bytes': deleted_bytes,
            'delete_failures': failures,
            'archive_and_recovery_files_deleted': False,
            'plugins_models_databases_modified': False,
        }
        tmp = BASE / ('.' + REPORT.name + '.tmp-' + str(os.getpid()))
        try:
            with tmp.open('x', encoding='utf-8') as f:
                json.dump(report, f, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            tmp.replace(REPORT)
        finally:
            tmp.unlink(missing_ok=True)
        emit(json.dumps({'msw_disk_housekeeping_v2': report}, ensure_ascii=False), flush=True)
        return report
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
