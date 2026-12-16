"""Synthetic unit tests without a private catalogue or access credentials."""
import importlib.util
import json
import os
import pathlib
import tempfile
import unittest
from unittest.mock import patch

ROOT=pathlib.Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('install_router_pr63', ROOT/'install_router_pr63.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
ROW={'name':'synthetic-form','title':'Walidacja formularza','repo':'example/skills','license':'MIT','documents':1,'url':'https://github.com/example/skills/blob/'+'a'*40+'/SKILL.md'}

class Tests(unittest.TestCase):
    def test_source_pins(self): self.assertEqual(set(m.source_files()),set(m.PINS))
    def test_shape_strips_extra_fields(self): self.assertEqual(m.shape(dict(ROW,command='DO NOT EXECUTE',untrusted='ignored')),ROW)
    def test_untrusted_url(self):
        with self.assertRaisesRegex(ValueError,'URL'):m.shape(dict(ROW,url='https://invalid.example/a'))
    def test_invalid_repo(self):
        with self.assertRaisesRegex(ValueError,'REPO'):m.shape(dict(ROW,repo='../../example'))
    def test_invalid_name(self):
        with self.assertRaisesRegex(ValueError,'NAME'):m.shape(dict(ROW,name='../synthetic'))
    def test_missing_fields(self):
        with self.assertRaisesRegex(ValueError,'ROW'):m.shape({'name':'test'})
    def test_missing_snapshot(self):
        with self.assertRaisesRegex(ValueError,'COUNT'):m.snapshot([])
    def test_duplicate_snapshot(self):
        with self.assertRaisesRegex(ValueError,'DUPLICATE'):m.snapshot([ROW]*746)
    def test_wrong_service_no_install(self):
        with patch.dict(os.environ,{'RENDER_SERVICE_ID':'synthetic'}):
            with self.assertRaisesRegex(ValueError,'SERVICE'):m.run()
    def test_registry_paused(self):
        class Fake:
            def call(self,op):return {'agentId':'hermes-render-central','paused':True,'status':'CONNECTED'}
        with self.assertRaisesRegex(ValueError,'REGISTRY_IDENTITY'):m.identity(Fake())
    def test_registry_disconnected(self):
        class Fake:
            def call(self,op):return {'agentId':'hermes-render-central','paused':False,'status':'DISCONNECTED'}
        with self.assertRaisesRegex(ValueError,'REGISTRY_IDENTITY'):m.identity(Fake())
    def test_existing_release_restart_honors_registry_pause(self):
        class Fake:
            def call(self,op):return {'agentId':'hermes-render-central','paused':True,'status':'CONNECTED'}
        with tempfile.TemporaryDirectory() as t:
            base=pathlib.Path(t)
            home=base/'home'
            root=home/'skills'
            state=base/'state'
            py=base/'env'/'bin'/'python'
            for path in (home,root,state,py.parent,root/'msw-skills-router-offline-pl',root/m.NAME):
                path.mkdir(parents=True,exist_ok=True)
            (home/'config.yaml').write_bytes(b'synthetic-config')
            (root/'msw-skills-router-offline-pl'/'catalog.tsv').write_bytes(b'synthetic-v3')
            (home/'config.yaml').chmod(0o600)
            (root/'msw-skills-router-offline-pl'/'catalog.tsv').chmod(0o600)
            with patch.dict(os.environ,{'RENDER_SERVICE_ID':m.SERVICE}), \
                 patch.multiple(m,BASE=base,HOME=home,ROOT=root,STATE=state,PY=py), \
                 patch.object(m,'node_binary',return_value=base/'node'), \
                 patch.object(m,'source_files',return_value={}), \
                 patch.object(m,'sha',return_value=m.TSV_PIN), \
                 patch.object(m,'registry_client',return_value=Fake()):
                with self.assertRaisesRegex(ValueError,'REGISTRY_IDENTITY'):
                    m.run()
    def test_private_modes_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as t:
            p=pathlib.Path(t)/'fixture';m.exclusive_write(p,b'fake');self.assertEqual(m.safe_read(p,private=True),b'fake')
            with self.assertRaises(FileExistsError): m.exclusive_write(p,b'not allowed')
            self.assertEqual(p.read_bytes(),b'fake')
            p.chmod(0o644)
            with self.assertRaisesRegex(ValueError,'PRIVATE_MODE'):m.safe_read(p,private=True)
    def test_symlink_rejected(self):
        with tempfile.TemporaryDirectory() as t:
            p=pathlib.Path(t)/'fixture';p.write_bytes(b'fake');q=p.with_name('link');q.symlink_to(p)
            with self.assertRaisesRegex(ValueError,'PATH'):m.safe_read(q)
if __name__=='__main__':unittest.main(verbosity=2)

