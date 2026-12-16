"""Verify old replicas are removed without deleting any active release or unique backup."""
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest import mock

from msw_engine import disk_dedup_v4 as m


class Tests(unittest.TestCase):
    def test_exact_mirror_and_release_hardlink_only(self):
        with tempfile.TemporaryDirectory() as d:
            vol = Path(d)
            base = vol / 'msw-hermes'
            base.mkdir()
            home = base / 'home'
            home.mkdir()
            (home / 'config.yaml').write_text('plugins: {}')
            release = base / 'releases/v0.23.0-2bd378ed1b8d'
            release.mkdir(parents=True)
            active = release / 'keep.bin'
            active.write_bytes(b'current release')
            (release / 'symbolic-link').symlink_to(active)
            cache = base / 'cache'
            cache.mkdir()
            (cache / 'CACHEDIR.TAG').write_text('Signature: 8a477f597d28d172789f06886806bc55')
            old_cache = cache / 'archive-v0'
            old_cache.mkdir()
            os.link(active, old_cache / 'hardlink')
            unique = old_cache / 'unique'
            unique.write_bytes(b'unique cache content')
            cpt2 = base / 'stage-merge07-20261112-cpt2'
            cpt3 = base / 'stage-merge07-20261112-cpt3'
            cpt2.mkdir()
            cpt3.mkdir()
            old = cpt2 / 'candidate.zip'
            old.write_bytes(b'exact stage duplicate')
            new = cpt3 / 'candidate.zip'
            new.write_bytes(b'exact stage duplicate')
            timestamp = time.time() - 30 * 86400
            for file in (active, unique, old, new):
                os.utime(file, (timestamp, timestamp))
            with (mock.patch.object(m, 'SERVICE', 'local-test'),
                  mock.patch.object(m, 'VOLUME', vol),
                  mock.patch.object(m, 'BASE', base),
                  mock.patch.object(m, 'ACTIVE', release),
                  mock.patch.object(m, 'CACHED', old_cache),
                  mock.patch.object(m, 'CLONE', cpt2),
                  mock.patch.object(m, 'KEPT', cpt3),
                  mock.patch.object(m, 'REPORT', base / 'receipt.json'),
                  mock.patch.object(m, 'LOCK', base / 'lock'),
                  mock.patch.dict(os.environ, {'RENDER_SERVICE_ID': 'local-test'})):
                result = m.run_once(emit=lambda *args, **kwargs: None)
                self.assertEqual(result['state'], 'completed')
                self.assertEqual(result['deleted_redundant_stage_files'], 1)
                self.assertEqual(result['deleted_release_hardlink_copies_from_cache'], 1)
                self.assertTrue(active.exists())
                self.assertTrue(new.exists())
                self.assertTrue(unique.exists())
                self.assertFalse(old.exists())
                self.assertFalse((old_cache / 'hardlink').exists())
                self.assertEqual(m.run_once()['state'], 'already_completed')

    def test_refuse_wrong_service(self):
        with mock.patch.dict(os.environ, {'RENDER_SERVICE_ID': 'other'}):
            self.assertEqual(m.run_once()['state'], 'wrong_service')


if __name__ == '__main__':
    unittest.main()
