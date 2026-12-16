"""Regression for a bounded, one-off Hermes disk cleanup."""
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest import mock

from msw_engine import disk_cleanup_r6 as m


class Tests(unittest.TestCase):
    def test_scoped_cleanup_and_identical_stage_only(self):
        with tempfile.TemporaryDirectory() as td:
            volume = Path(td)
            base = volume / "msw-hermes"
            (base / "home").mkdir(parents=True)
            (base / "home/config.yaml").write_text("plugins: {}")
            cache = base / "cache/archive-v0"
            cache.mkdir(parents=True)
            (base / "cache/CACHEDIR.TAG").write_text(
                "Signature: 8a477f597d28d172789f06886806bc55"
            )
            unique = cache / "expired-disposable"
            unique.write_bytes(b"old cache")
            live = base / "home/active.so"
            live.write_bytes(b"critical active content")
            link = cache / "old-hardlink"
            os.link(live, link)
            fresh = cache / "new-cache"
            fresh.write_bytes(b"fresh")
            secret = cache / "model.gguf"
            secret.write_bytes(b"weights")
            old = base / "stage-merge07-20261112-cpt2"
            new = base / "stage-merge07-20261112-cpt3"
            old.mkdir()
            new.mkdir()
            (old / "copied.txt").write_bytes(b"identical")
            (new / "copied.txt").write_bytes(b"identical")
            (old / "unique.txt").write_bytes(b"only once")
            (new / "unique.txt").write_bytes(b"different")
            (old / "backup.sqlite").write_bytes(b"db")
            (new / "backup.sqlite").write_bytes(b"db")
            t = time.time() - 50 * 86400
            for file in [unique, live, secret, old / "copied.txt",
                         old / "unique.txt", old / "backup.sqlite"]:
                os.utime(file, (t, t))
            with (
                mock.patch.object(m, "SERVICE", "local-test"),
                mock.patch.object(m, "BASE", base),
                mock.patch.object(m, "VOLUME", volume),
                mock.patch.object(m, "CACHE", cache),
                mock.patch.object(m, "TAG", base / "cache/CACHEDIR.TAG"),
                mock.patch.object(m, "OLD_STAGE", old),
                mock.patch.object(m, "KEEP_STAGE", new),
                mock.patch.object(m, "LOCK", base / "lock"),
                mock.patch.object(m, "REPORT", base / "report.json"),
                mock.patch.dict(os.environ, {"RENDER_SERVICE_ID": "local-test"}),
            ):
                done = m.run_once(emit=lambda *args, **kwargs: None)
                self.assertEqual(done["state"], "completed")
                self.assertEqual(done["cache"]["deleted"], 2)
                self.assertEqual(done["stage"]["exact_matches_removed"], 1)
                self.assertTrue(live.exists())
                self.assertTrue(fresh.exists())
                self.assertTrue(secret.exists())
                self.assertTrue((old / "unique.txt").exists())
                self.assertTrue((old / "backup.sqlite").exists())
                self.assertTrue((new / "copied.txt").exists())
                self.assertFalse(unique.exists())
                self.assertFalse(link.exists())
                self.assertFalse((old / "copied.txt").exists())
                self.assertEqual(m.run_once()["state"], "already_completed")

    def test_rejects_wrong_service(self):
        with mock.patch.dict(os.environ, {"RENDER_SERVICE_ID": "other"}):
            self.assertEqual(m.run_once()["state"], "wrong_service")

    def test_protects_config_and_models(self):
        for name in ("config.yaml.tmp", "model.gguf", "backup.tar",
                     "token.txt", "journal.sqlite", "secret.json"):
            self.assertTrue(m.protected(name))
        self.assertFalse(m.protected("old-build-data.tmp"))


if __name__ == "__main__":
    unittest.main()
