"""Regression: old copies removed only from disposable scratch, archives retained."""
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest import mock

from msw_engine import disk_housekeeping_v2 as m


class Tests(unittest.TestCase):
    def test_strict_scope(self):
        self.assertIn('secret', m.PROTECTED_NAMES)
        self.assertTrue(m._protected(Path('config.yaml.tmp')))
        self.assertTrue(m._protected(Path('model.gguf.bak')))
        self.assertFalse(m._protected(Path('partial.download')))
        self.assertFalse(m._valid_base(Path('/tmp'), Path('/tmp/msw-hermes-missing')))

    def test_live_safe(self):
        with tempfile.TemporaryDirectory() as t:
            volume = Path(t)
            base = volume / 'msw-hermes'
            base.mkdir()
            cache = base / 'cache'
            cache.mkdir()
            backups = base / 'claim-recovery-backups'
            backups.mkdir()
            releases = base / 'releases'
            releases.mkdir()
            old = time.time() - 20 * 86400
            old_archive = backups / 'recovery-1.tar.gz'
            old_archive.write_bytes(b'ABCD')
            os.utime(old_archive, (old, old))
            other_archive = releases / 'recovery-2.tar.gz'
            other_archive.write_bytes(b'ABCD')
            os.utime(other_archive, (old, old))
            partial = cache / 'temporary.part'
            partial.write_bytes(b'x' * 128)
            os.utime(partial, (old, old))
            canonical = cache / 'same.txt'
            canonical.write_bytes(b'copy data')
            duplicate = cache / 'same.txt.bak'
            duplicate.write_bytes(b'copy data')
            os.utime(duplicate, (old, old))
            fresh = cache / 'recent.tmp'
            fresh.write_bytes(b'fresh')
            config = cache / 'config.yaml.tmp'
            config.write_bytes(b'important')
            os.utime(config, (old, old))
            weights = cache / 'model.gguf.old'
            weights.write_bytes(b'model')
            os.utime(weights, (old, old))
            real_backup = base / 'backups'
            real_backup.mkdir()
            database = real_backup / 'recovery.sqlite'
            database.write_bytes(b'database')
            (cache / 'evil-dir').symlink_to(real_backup, target_is_directory=True)
            with (mock.patch.object(m, 'SERVICE', 'local-test'),
                  mock.patch.object(m, 'VOLUME', volume),
                  mock.patch.object(m, 'BASE', base),
                  mock.patch.object(m, 'REPORT', base / 'disk-2.json'),
                  mock.patch.object(m, 'LOCK', base / 'disk-2.lock'),
                  mock.patch.dict(os.environ, {'RENDER_SERVICE_ID': 'local-test'}),
                  mock.patch.object(m, '_valid_base', return_value=True)):
                result = m.run_once(emit=lambda *args, **kwargs: None)
                self.assertEqual(result['state'], 'completed')
                self.assertEqual(result['deleted_expired_scratch_or_verified_copies'], 2)
                self.assertFalse(partial.exists())
                self.assertFalse(duplicate.exists())
                for important in [old_archive, other_archive, database, config, weights, fresh, canonical]:
                    self.assertTrue(important.exists(), str(important))
                self.assertFalse(result['archive_and_recovery_files_deleted'])
                self.assertEqual(m.run_once()['state'], 'already_completed')

    def test_refuse_wrong_server(self):
        with mock.patch.dict(os.environ, {'RENDER_SERVICE_ID': 'wrong'}):
            self.assertEqual(m.run_once()['state'], 'wrong_service')


if __name__ == '__main__':
    unittest.main()
