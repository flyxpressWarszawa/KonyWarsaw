"""Verify old cache hardlink cleanup never removes active or unique files."""
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest import mock
from msw_engine import disk_cache_links_v5 as m

class Tests(unittest.TestCase):
    def test_only_linked_old_cache_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            volume=Path(tmp)
            base=volume/'msw-hermes'
            home=base/'home'
            home.mkdir(parents=True)
            cache=base/'cache'
            cache.mkdir()
            (cache/'CACHEDIR.TAG').write_text('Signature: 8a477f597d28d172789f06886806bc55')
            old=cache/'archive-v0'
            old.mkdir()
            (home/'config.yaml').write_text('plugins: {}')
            original=home/'live.bin'
            original.write_bytes(b'current binary')
            linked=old/'old-link'
            os.link(original,linked)
            unique=old/'fresh-unique'
            unique.write_bytes(b'unique cache file')
            timestamp=time.time()-45*86400
            os.utime(original,(timestamp,timestamp))
            with (mock.patch.object(m,'SERVICE','test'),
                  mock.patch.object(m,'VOLUME',volume),
                  mock.patch.object(m,'BASE',base),
                  mock.patch.object(m,'HOME',home),
                  mock.patch.object(m,'CACHE',old),
                  mock.patch.object(m,'REPORT',base/'receipt.json'),
                  mock.patch.object(m,'LOCK',base/'lock'),
                  mock.patch.dict(os.environ, {'RENDER_SERVICE_ID':'test'})):
                result=m.run_once(emit=lambda *args,**kwargs:None)
                self.assertEqual(result['cache_hardlinks_unlinked'],1)
                self.assertTrue(original.exists())
                self.assertTrue(unique.exists())
                self.assertFalse(linked.exists())
                self.assertEqual(m.run_once()['state'],'already_completed')

    def test_wrong_service(self):
        self.assertEqual(m.run_once()['state'],'wrong_service')


if __name__=='__main__':
    unittest.main()
