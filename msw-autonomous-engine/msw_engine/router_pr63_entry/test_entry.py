"""Synthetic tests; no private catalogue or access credentials required."""
import importlib.util,json, os, pathlib, sys, tempfile, types, unittest
from unittest.mock import patch
ROOT=pathlib.Path(__file__).parent
spec=importlib.util.spec_from_file_location('install_entry',ROOT/'install_entry.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
spec=importlib.util.spec_from_file_location('route_entry',ROOT/'plugin'/'__init__.py');p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p)
def decode(result):return json.loads(result['message'][result['message'].index('{'):])
def response(status='CANDIDATES_ONLY',candidate='form-handling'):
 return {'status':status,'industry':'unknown','intent':'form-repair','matches':[{'id':candidate,'pinned':True,'reviewRequired':True,'actionsExecuted':False}] if candidate else []}
class Unit(unittest.TestCase):
 def test_config_preserves_bytes(self):
  raw=b'# comments remain\nplugins:\n  enabled:\n  - msw-control # existing\n  - msw-server-agents\n  disabled: []\nmodel: unchanged\n';out,changed=m.append_enabled(raw);self.assertTrue(changed);self.assertEqual(out,raw.replace(b'  disabled:',b'  - msw-router-pr63-entry\n  disabled:'));self.assertEqual(m.append_enabled(out),(out,False))
 def test_config_explicit_disabled(self):
  with self.assertRaisesRegex(ValueError,'DISABLED'):m.append_enabled(b'plugins:\n  enabled:\n  - a\n  disabled: [msw-router-pr63-entry]\n')
 def test_config_entry_disabled(self):
  with self.assertRaisesRegex(ValueError,'EXPLICIT_DISABLED'):m.append_enabled(b'plugins:\n  enabled:\n  - a\n  entries:\n    msw-router-pr63-entry:\n      enabled: false\n')
 def test_config_flow_refused(self):
  with self.assertRaisesRegex(ValueError,'LAYOUT'):m.append_enabled(b'plugins:\n  enabled: [a]\n')
 def test_pins(self):self.assertEqual(set(m.pinned(ROOT.resolve()/'plugin',m.PINS)),set(m.PINS))
 def test_restart_honors_registry_pause_before_state_change(self):
  class Paused:
   def call(self,op):self.assert_op=op;return {'agentId':'hermes-render-central','paused':True,'status':'CONNECTED'}
  with tempfile.TemporaryDirectory() as t:
   base=pathlib.Path(t).resolve();home=base/'home';py=base/'env'/'bin'/'python';state=base/'state'
   for path in (home,home/'plugins',home/'skills',py.parent):path.mkdir(parents=True,exist_ok=True)
   py.write_bytes(b'')
   with patch.dict(os.environ,{'RENDER_SERVICE_ID':m.SERVICE}),patch.multiple(m,BASE=base,HOME=home,PY=py,STATE=state),patch.object(m,'registry_client',return_value=Paused()):
    with self.assertRaisesRegex(ValueError,'REGISTRY_IDENTITY'):m.run()
   self.assertFalse(state.exists())
 def test_disconnected_registry_refused(self):
  class Disconnected:
   def call(self,op):return {'agentId':'hermes-render-central','paused':False,'status':'DISCONNECTED'}
  with self.assertRaisesRegex(ValueError,'REGISTRY_IDENTITY'):m.identity(Disconnected())
 def test_scope_and_channel(self):
  with patch.object(p,'_route',side_effect=AssertionError('unexpected execution')):
   for q,platform,parent in [('Napraw formularz','cli',''),('MSW ROUTER: Napraw formularz','telegram',''),('MSW ROUTER: Napraw formularz','api_server',''),('MSW ROUTER: Napraw formularz','cli','sub'),('MSW ROUTER: Napraw formularz','','')]:self.assertIsNone(p.route_hook(user_message=q,platform=platform,parent_session_id=parent))
 def test_private_input_refused(self):
  with patch.object(p,'_route',side_effect=AssertionError('unexpected execution')):
   for q in ['test@example.invalid','nr +48 000 000 000','Warszawa 00-000','hasło test','https://invalid.example']:
    self.assertEqual(decode(p.route_hook(user_message='MSW ROUTER: '+q,platform='cli'))['status'],'PRIVATE_INPUT_REFUSED')
 def test_empty(self):self.assertEqual(decode(p.route_hook(user_message='MSW ROUTER:',platform='cli'))['status'],'INVALID_INPUT')
 def test_natural_route(self):
  fake=types.SimpleNamespace(get_hermes_home=lambda:'/synthetic')
  with patch.dict(sys.modules,{'hermes_constants':fake}),patch.object(p,'_route',return_value=response()) as route:
   result=p.route_hook(user_message='Dobierz instrukcję dla zadania: Napraw formularz.',platform='cli');self.assertEqual(result['action'],'block');data=decode(result);self.assertEqual(data['candidateIds'],['form-handling']);self.assertEqual(data['modelCalls'],0);self.assertFalse(data['actionsExecuted']);route.assert_called_once_with('Napraw formularz.','/synthetic')
 def test_no_match(self):
  fake=types.SimpleNamespace(get_hermes_home=lambda:'/synthetic')
  with patch.dict(sys.modules,{'hermes_constants':fake}),patch.object(p,'_route',return_value=response('NO_MATCH',None)):
   self.assertEqual(decode(p.route_hook(user_message='MSW ROUTER: wyślij SMS',platform='cli'))['candidateIds'],[])
 def test_unpinned_candidate_refused(self):
  fake=types.SimpleNamespace(get_hermes_home=lambda:'/synthetic');bad=response();bad['matches'][0]['pinned']=False
  with patch.dict(sys.modules,{'hermes_constants':fake}),patch.object(p,'_route',return_value=bad):
   self.assertEqual(decode(p.route_hook(user_message='MSW ROUTER: test',platform='cli'))['status'],'HOLD')
 def test_failure_hold(self):
  fake=types.SimpleNamespace(get_hermes_home=lambda:'/synthetic')
  with patch.dict(sys.modules,{'hermes_constants':fake}),patch.object(p,'_route',side_effect=RuntimeError('sensitive diagnostics')):
   result=p.route_hook(user_message='MSW ROUTER: synthetic task',platform='cli');self.assertEqual(decode(result)['status'],'HOLD');self.assertNotIn('sensitive diagnostics',result['message']);self.assertNotIn('synthetic task',result['message'])
if __name__=='__main__':unittest.main(verbosity=2)

