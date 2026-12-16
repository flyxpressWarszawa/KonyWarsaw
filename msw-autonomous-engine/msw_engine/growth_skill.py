"""Publish one trusted, generated Markdown procedure. Never load remote text or code."""
from __future__ import annotations

import fcntl
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from typing import Callable

NAME = "msw-rozwoj-operacyjny"
LIMIT = 24_000
_CATALOG = """import json,sys
def offline(event,args):
    if event in ('socket.connect','socket.sendto','socket.getaddrinfo','socket.bind'):
        raise PermissionError('offline')
sys.addaudithook(offline)
from tools.skills_tool import _skill_catalog
all_rows = sys.argv[2] == '1'
rows = _skill_catalog(skip_disabled=not all_rows, include_hidden=all_rows)
print('GROWTH_INDEX '+json.dumps([[r['name'],r['load_name'],str(r['path'])] for r in rows
      if sys.argv[1] in (r['name'].casefold(),r['load_name'].casefold())]))
"""


def _check(ok):
    if not ok:
        raise ValueError("growth_skill_check")


def _native(home, include_disabled, name=NAME):
    env = dict(PATH=f"{Path(sys.executable).parent}:/usr/local/bin:/usr/bin:/bin",
               HOME=str(home), HERMES_HOME=str(home), LANG="C.UTF-8",
               HERMES_ENABLE_PROJECT_PLUGINS="0", NO_COLOR="1")
    out = subprocess.run([sys.executable, "-I", "-B", "-c", _CATALOG, name, str(int(include_disabled))],
                         cwd=home, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, timeout=20, check=True).stdout
    lines = [line[13:] for line in out.splitlines() if line.startswith(b"GROWTH_INDEX ")]
    _check(len(lines) == 1)
    return [tuple(row) for row in json.loads(lines[0])]


def _directory(p):
    s = p.lstat()
    _check(p.resolve() == p and stat.S_ISDIR(s.st_mode)
           and s.st_uid == os.geteuid() and not s.st_mode & 0o022)


def _snapshot(path):
    _directory(path.parent)
    _check(list(path.parent.iterdir()) == [path])
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        s = os.fstat(f.fileno())
        _check(stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and s.st_size <= LIMIT
               and s.st_uid == os.geteuid() and not s.st_mode & 0o022)
        return f.read(LIMIT + 1), s.st_dev, s.st_ino, stat.S_IMODE(s.st_mode)


def _write(path, raw, mode=0o600):
    with path.open("xb") as f:
        os.fchmod(f.fileno(), mode)
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())


def publish(home: Path, raw: bytes, previous: bytes | None, permitted: Callable[[], bool],
            discover: Callable = _native, *, name: str = NAME) -> str:
    """Compare with the last trusted version, stage, publish and verify native visibility."""
    _check(name in (NAME, "msw-diagnoza-kolejki"))
    if discover is _native:
        discover = lambda h, all_rows: _native(h, all_rows, name)
    _check(type(raw) is bytes and len(raw) <= LIMIT and b"\0" not in raw)
    lines = raw.decode("utf-8").splitlines()
    _check(len(lines) >= 5 and lines[:2] == ["---", "name: " + name]
           and lines[2].startswith("description: ") and lines[2][13:].strip()
           and lines[3] == "---" and any(x.strip() for x in lines[4:]))
    root = home / "skills"
    path = root / name / "SKILL.md"
    _directory(home)
    _directory(root)
    lock = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _check(permitted() is True)
        _check(all(p == path.parent for p in root.rglob("*") if p.name.casefold() == name))
        before = _snapshot(path) if os.path.lexists(path.parent) else None
        match = [(name, name, str(path))]
        _check(discover(home, True) == (match if before else []))
        if before:
            _check(discover(home, False) == match)
            if before[0] == raw:
                _check(_snapshot(path) == before)
                return "verified"
            _check(before[0] == previous)
        else:
            _check(previous is None)
        with tempfile.TemporaryDirectory(dir=home, prefix=".growth-") as tmp:
            trial = Path(tmp)
            stage = trial / "skills" / name / "SKILL.md"
            stage.parent.mkdir(mode=0o700, parents=True)
            _write(stage, raw)
            installed = _snapshot(stage)
            _check(installed[0] == raw and discover(trial, False) == [(name, name, str(stage))])
            if before:
                _write(trial / "previous", previous, before[3])
            _check(permitted() is True and _snapshot(stage) == installed)
            _directory(root)
            if before:
                _check(_snapshot(path) == before)
                os.replace(stage, path)
            else:
                _check(not os.path.lexists(path.parent))
                stage.parent.rename(path.parent)
            try:
                _check(discover(home, False) == match and _snapshot(path) == installed)
            except Exception:
                # Do not revert any edit or replacement made by another writer.
                if _snapshot(path) == installed:
                    if before:
                        os.replace(trial / "previous", path)
                    else:
                        path.unlink()
                        path.parent.rmdir()
                raise
            return "updated" if before else "created"
    finally:
        os.close(lock)
