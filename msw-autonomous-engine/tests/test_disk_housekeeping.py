"""Regression: cleanup cannot touch persistent state or symlinks."""
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest import mock

from msw_engine import disk_housekeeping as m


class TestDiskHousekeeping(unittest.TestCase):
    def test_strict_scope(self):
        self.assertTrue(m._cache_file(("msw-hermes", "home", ".cache", "pip", "http", "old.body")))
        self.assertTrue(m._cache_file(("msw-hermes", "home", "plugins", "a", "__pycache__", "a.pyc")))
        for value in [
            ("msw-hermes", "home", "plugins", "a", "plugin.yaml"),
            ("msw-hermes", "backups", "snapshot.sqlite3"),
            ("msw-hermes", "home", ".cache", "huggingface", "model.blob"),
            ("other", ".cache", "pip", "old.body"),
        ]:
            self.assertFalse(m._cache_file(value))

    def test_fresh_files_and_backups_remain_untouched(self):
        with tempfile.TemporaryDirectory() as t:
            volume = Path(t)
            base = volume / "msw-hermes"
            cache = base / "home" / ".cache" / "pip"
            cache.mkdir(parents=True)
            backup = base / "backups"
            backup.mkdir()
            old = cache / "old.bin"
            old.write_bytes(b"x" * 4096)
            timestamp = time.time() - 5 * 86400
            os.utime(old, (timestamp, timestamp))
            fresh = cache / "new.bin"
            fresh.write_bytes(b"fresh")
            essential = backup / "data.sqlite"
            essential.write_bytes(b"essential")
            (base / "backups-link").symlink_to(backup, target_is_directory=True)
            with (
                mock.patch.object(m, "SERVICE", "local-test"),
                mock.patch.object(m, "VOLUME", volume),
                mock.patch.object(m, "BASE", base),
                mock.patch.object(m, "REPORT", base / "receipt.json"),
                mock.patch.object(m, "LOCK", base / "run.lock"),
                mock.patch.object(m, "_source_ok", return_value=True),
                mock.patch.dict(os.environ, {"RENDER_SERVICE_ID": "local-test"}),
            ):
                done = m.run_once(emit=lambda *args, **kwargs: None)
                self.assertEqual(done["state"], "completed")
                self.assertEqual(done["deleted_cache_files"], 1)
                self.assertFalse(old.exists())
                self.assertTrue(fresh.exists())
                self.assertTrue(essential.exists())
                self.assertEqual(m.run_once()["state"], "already_completed")

    def test_refuses_wrong_service(self):
        with mock.patch.dict(os.environ, {"RENDER_SERVICE_ID": "wrong"}):
            self.assertEqual(m.run_once()["state"], "not_render_hermes")


if __name__ == "__main__":
    unittest.main()
