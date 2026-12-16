"""Synthetic filesystem and Hermes catalog tests for the managed procedure."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from msw_engine import growth_skill as g

RAW = f"---\nname: {g.NAME}\ndescription: Test\n---\n\n# Próba\n".encode()
NEXT = RAW + b"More.\n"


def index(home, include_disabled):
    path = home / "skills" / g.NAME / "SKILL.md"
    return [(g.NAME, g.NAME, str(path))] if path.is_file() else []


class GrowthSkillTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.root = self.home / "skills"
        self.root.mkdir()
        self.path = self.root / g.NAME / "SKILL.md"

    def publish(self, raw=RAW, old=None, allowed=lambda: True, discover=index):
        return g.publish(self.home, raw, old, allowed, discover)

    def test_create_resume_update(self):
        self.assertEqual(self.publish(), "created")
        version = self.path.stat().st_ino
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.publish(), "verified")
        self.assertEqual(version, self.path.stat().st_ino)
        self.assertEqual(self.publish(NEXT, RAW), "updated")
        self.assertEqual(self.path.read_bytes(), NEXT)
        self.assertEqual(self.publish(NEXT, RAW), "verified")
        self.assertEqual(list(self.home.iterdir()), [self.root])

    def test_missing_or_changed_previous(self):
        with self.assertRaises(ValueError):
            self.publish(NEXT, RAW)
        self.publish()
        for prior in (None, b"wrong"):
            with self.assertRaises(ValueError):
                self.publish(NEXT, prior)
        self.assertEqual(self.path.read_bytes(), RAW)

    def test_format_and_bound(self):
        for bad in (b"", RAW + b"\x00", RAW + b"x" * g.LIMIT, RAW + b"\xff",
                    RAW.replace(b"Test", b" "), RAW.replace(b"name:", b"title:")):
            with self.assertRaises(ValueError):
                self.publish(bad)
        self.assertFalse(self.path.exists())

    def test_pause_right_before_publish(self):
        for permitted in (iter([False]), iter([True, False])):
            with self.assertRaises(ValueError):
                self.publish(allowed=lambda: next(permitted))
            self.assertFalse(self.path.parent.exists())

    def test_trial_and_native_collision(self):
        for discover in (lambda h, d: [], lambda h, d: [(g.NAME, g.NAME, "/elsewhere")]):
            with self.assertRaises(ValueError):
                self.publish(discover=discover)
        self.assertFalse(self.path.exists())
        (self.root / "other" / g.NAME.upper()).mkdir(parents=True)
        with self.assertRaises(ValueError):
            self.publish()

    def test_inactive_or_hidden(self):
        self.publish()
        with self.assertRaises(ValueError):
            self.publish(NEXT, RAW, discover=lambda h, d: index(h, d) if d else [])
        self.assertEqual(self.path.read_bytes(), RAW)

    def test_restore_after_catalog_failure(self):
        def fail(h, d):
            if h == self.home and self.path.exists() and self.path.read_bytes() == NEXT:
                raise TimeoutError
            return index(h, d)
        with self.assertRaises(TimeoutError):
            self.publish(NEXT, discover=fail)
        self.assertFalse(self.path.parent.exists())
        self.publish()
        with self.assertRaises(TimeoutError):
            self.publish(NEXT, RAW, discover=fail)
        self.assertEqual(self.path.read_bytes(), RAW)

    def test_no_rollback_over_another_writer(self):
        self.publish()
        def edit(h, d):
            if h == self.home and self.path.read_bytes() == NEXT:
                self.path.write_bytes(b"other")
                return []
            return index(h, d)
        with self.assertRaises(ValueError):
            self.publish(NEXT, RAW, discover=edit)
        self.assertEqual(self.path.read_bytes(), b"other")

    def test_no_write_over_late_change(self):
        self.publish()
        def change(h, d):
            if h != self.home:
                self.path.write_bytes(b"changed")
            return index(h, d)
        with self.assertRaises(ValueError):
            self.publish(NEXT, RAW, discover=change)
        self.assertEqual(self.path.read_bytes(), b"changed")

    def test_links_and_extra_files(self):
        self.path.parent.symlink_to(self.home)
        with self.assertRaises(ValueError):
            self.publish()
        self.path.parent.unlink()
        self.publish()
        extra = self.path.with_name("unrelated")
        extra.touch()
        with self.assertRaises(ValueError):
            self.publish()
        extra.unlink()
        copy = self.home / "copy"
        os.link(self.path, copy)
        with self.assertRaises(ValueError):
            self.publish()
        self.path.unlink()
        self.path.symlink_to(copy)
        with self.assertRaises(OSError):
            self.publish()
        self.assertEqual(copy.read_bytes(), RAW)

    def test_unsafe_root(self):
        self.root.chmod(0o777)
        with self.assertRaises(ValueError):
            self.publish()

    def test_native_command_contract(self):
        self.publish()
        rows = index(self.home, False)
        with patch.object(subprocess, "run") as run:
            run.return_value.stdout = b"noise\nGROWTH_INDEX " + json.dumps(rows).encode() + b"\n"
            self.assertEqual(g._native(self.home, False), rows)
            args = run.call_args.args[0]
            self.assertEqual(args[1:4], ["-I", "-B", "-c"])
            self.assertEqual(args[-2:], [g.NAME, "0"])
            self.assertEqual(run.call_args.kwargs["env"]["HERMES_HOME"], str(self.home))
            compile(args[4], "catalog", "exec")
            run.return_value.stdout = b""
            with self.assertRaises(ValueError):
                g._native(self.home, True)
