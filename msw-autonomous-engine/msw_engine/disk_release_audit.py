"""Read-only targeted inventory of old releases/staging on the Hermes volume."""
from __future__ import annotations
from collections import defaultdict
import fcntl
import json
import os
from pathlib import Path
import stat
import time

BASE = Path('/var/data/msw-hermes')
REPORT = BASE / 'disk-release-audit-20261214-r1.json'
LOCK = BASE / 'disk-release-audit-20261214-r1.lock'
ROOTS = ('releases', 'native-recovery', 'repair09', 'dependencies',
         'stage-merge07-20261112-cpt2', 'stage-merge07-20261112-cpt3', 'cache')
TIME_BUDGET = 18
ENTRY_BUDGET = 150000

def audit():
    if os.getenv('RENDER_SERVICE_ID') != 'srv-dbltdb9srm7s73ec0v00':
        return {'state': 'wrong_service'}
    if BASE.is_symlink() or BASE.resolve() != BASE or not BASE.is_dir():
        return {'state': 'invalid_base'}
    fd = os.open(LOCK, os.O_CREAT | os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {'state': 'already_running'}
        if REPORT.exists():
            return {'state': 'already_completed', 'report': REPORT.name}
        deadline = time.monotonic() + TIME_BUDGET
        volume_id = BASE.lstat().st_dev
        now = time.time()
        result = {}
        all_seen = 0
        for name in ROOTS:
            root = BASE / name
            if (not root.is_dir() or root.is_symlink()
                    or root.lstat().st_dev != volume_id):
                continue
            groups = defaultdict(lambda: [0, 0, 0.0, now, 0])
            stack = [root]
            seen = 0
            errors = 0
            while stack and all_seen < ENTRY_BUDGET and time.monotonic() < deadline:
                folder = stack.pop()
                try:
                    with os.scandir(folder) as it:
                        for item in it:
                            if all_seen >= ENTRY_BUDGET or time.monotonic() >= deadline:
                                break
                            seen += 1
                            all_seen += 1
                            try:
                                st = item.stat(follow_symlinks=False)
                            except OSError:
                                errors += 1
                                continue
                            if st.st_dev != volume_id or stat.S_ISLNK(st.st_mode):
                                continue
                            rel = Path(item.path).relative_to(root).parts
                            if not rel:
                                continue
                            group = rel[0]
                            if stat.S_ISDIR(st.st_mode):
                                stack.append(Path(item.path))
                                continue
                            if not stat.S_ISREG(st.st_mode):
                                continue
                            row = groups[group]
                            row[0] += 1
                            row[1] += st.st_blocks * 512
                            row[2] = max(row[2], st.st_mtime)
                            row[3] = min(row[3], st.st_mtime)
                            row[4] += int(st.st_nlink != 1)
                except OSError:
                    errors += 1
            leader = []
            for group, row in sorted(groups.items(), key=lambda x: -x[1][1])[:28]:
                # Values are internal relative directory names, never file contents.
                safe = ''.join(c for c in group if c.isascii() and (c.isalnum() or c in '-._'))[:85]
                leader.append({'entry': safe, 'files': row[0],
                               'allocated_bytes': row[1],
                               'newest_age_days': round((now-row[2])/86400, 1),
                               'oldest_age_days': round((now-row[3])/86400, 1),
                               'hardlinked_files': row[4]})
            result[name] = {'entries_scanned': seen, 'file_groups': len(groups),
                            'errors': errors, 'groups': leader,
                            'incomplete': bool(stack or all_seen >= ENTRY_BUDGET
                                               or time.monotonic() >= deadline)}
        report = {'state': 'completed', 'schema': 'msw.disk.release.audit.v1',
                  'roots': result, 'total_entries_scanned': all_seen,
                  'no_files_removed': True}
        temp = BASE / ('.' + REPORT.name + '.tmp-' + str(os.getpid()))
        try:
            with temp.open('x') as out:
                json.dump(report, out, ensure_ascii=False)
                out.flush()
                os.fsync(out.fileno())
            temp.replace(REPORT)
        finally:
            temp.unlink(missing_ok=True)
        print(json.dumps({'msw_disk_release_audit': report}, ensure_ascii=False), flush=True)
        return report
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
