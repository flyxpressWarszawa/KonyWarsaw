"""MSW Atlas final ten staged local compatibility previews, reverse order.

Every source is an already-verified, revision-pinned Atlas candidate. This does
NOT run the upstream network/provider/phone/payment/browser implementations.
Each local adapter is a real callable Hermes tool, tested offline in isolation,
scanner checked, and enabled atomically with a readback. The original source
remains in its isolated profile. No automatic external operations or spending.
"""
import copy
import fcntl
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
SERVICE="srv-dbltdb9srm7s73ba0vlg"
BASE=Path("/var/data/msw-hermes")
HOME=BASE/"home"
ATLAS=BASE/"atlas-20261214-a2"
VENV=BASE/"envs/v0.23.0-2bd378ed1b8d/bin/python"
DATA=json.loads("{\"hermes-cloud-file-manager\":{\"revision\":\"9e08f6a37153ec56a1a1d4b8e23eb5ae955b334a\",\"profile\":\"atlas\",\"tool\":\"msw_cloud_file_path_preview\",\"description\":\"Local path validation for manually provided relative file paths; does not browse, read, write, or sync files.\",\"sample\":\"docs/guide.txt\",\"expected\":\"allowed\",\"body\":\"    x=s.strip().replace('\\\\\\\\','/')\\n    segments=x.split('/')\\n    safe=bool(re.fullmatch(r'[A-Za-z0-9_.\\\\-/]{1,260}',x)) and not x.startswith('/') and len(segments)<=12 and all(p not in ('','.','..') for p in segments)\\n    if any(p.lower() in ('.ssh','.aws','.env','secrets','credentials') for p in segments):safe=False\\n    return good({'allowed':safe,'relative_path':x if safe else None,'files_read':0,'files_written':0,'remote_access':False})\"},\"github-copilot\":{\"revision\":\"49f0c0fa124107ab6e672dfe187ddd669f648bd6\",\"profile\":\"github-copilot\",\"tool\":\"msw_copilot_code_review_preview\",\"description\":\"Offline textual code-structure summary of manually provided code, without GitHub API or Copilot model inference.\",\"sample\":\"def hello():\\n    return 'MSW' # TODO review\",\"expected\":\"lines\",\"body\":\"    lines=s.splitlines()\\n    todo=sum('TODO' in line.upper() for line in lines)\\n    funcs=sum(bool(re.match(r'^\\\\s*(?:async\\\\s+)?def\\\\s+[A-Za-z_][A-Za-z0-9_]*\\\\s*\\\\(',line)) for line in lines)\\n    return good({'lines':len(lines),'functions':funcs,'todo_markers':todo,'reviewed_by_model':False,'github_accessed':False,'code_executed':False})\"},\"feishu-context-archive\":{\"revision\":\"c14326c8b7fa909173bf2d0c688b9e439bad68ad\",\"profile\":\"atlas\",\"tool\":\"msw_feishu_context_counts\",\"description\":\"Offline metadata counts for sanitized pasted message lines; no access to Feishu or archiving.\",\"sample\":\"agent: Dzień dobry\\nklient: zgłoszenie testowe\",\"expected\":\"message_count\",\"body\":\"    lines=[x for x in s.splitlines() if x.strip()]\\n    if len(lines)>60:return bad('too_many_lines')\\n    labels={}\\n    for line in lines:\\n        label=line.split(':',1)[0].strip().lower() if ':' in line else 'unlabeled'\\n        label=label if label in ('agent','operator','klient','system') else 'other'\\n        labels[label]=labels.get(label,0)+1\\n    return good({'message_count':len(lines),'speaker_counts':labels,'contains_address_sign':('@' in s),'archived':False,'feishu_connected':False})\"},\"elevenlabs-music\":{\"revision\":\"a2cd37a61a887b9f82125be046bb7e096e349610\",\"profile\":\"atlas\",\"tool\":\"msw_elevenlabs_music_brief\",\"description\":\"Manual original soundtrack production brief, no playback, generation, streaming, or proprietary-music imitation.\",\"sample\":\"oryginalne spokojne tło filmu promocyjnego SPA\",\"expected\":\"brief\",\"body\":\"    description=' '.join(s.split())\\n    if not description:return bad('empty')\\n    energy='calm' if any(k in description.lower() for k in ('spokoj','ambient','relaks')) else 'moderate'\\n    return good({'brief':{'description':description[:240],'energy':energy,'instrumentation':'original ambient instrumental','duration_seconds':30,'commercial_license_review':True},'audio_generated':False,'music_played':False,'provider_called':False})\"},\"cua-spaces\":{\"revision\":\"82bb8d31517d2d1b8f1ef7f64701558dcac8aea9\",\"profile\":\"atlas\",\"tool\":\"msw_cua_spaces_manual_plan\",\"description\":\"Manual interface-test plan from supplied steps; no computer control, screenshots, or clicking.\",\"sample\":\"otwórz stronę -> znajdź formularz -> sprawdź pola\",\"expected\":\"steps\",\"body\":\"    steps=[p.strip() for p in re.split(r'\\\\s*->\\\\s*|\\\\n',s) if p.strip()]\\n    if len(steps)>12:return bad('steps_limit')\\n    if not steps:return bad('empty')\\n    return good({'steps':[{'number':i+1,'instruction':step[:200],'status':'not_executed'} for i,step in enumerate(steps)],'computer_control_enabled':False,'screenshots_taken':0,'actions_executed':0})\"},\"claude-subscription-directsdk-experimental\":{\"revision\":\"2fadff8773c28cc499e3688fe43e54bec8bbfc87\",\"profile\":\"claude-subscription-directsdk\",\"tool\":\"msw_claude_subscription_route_dryrun\",\"description\":\"Dry-run model ID validation only; does not connect to Claude subscription, API, or payment routes.\",\"sample\":\"claude-sonnet-test\",\"expected\":\"model_id\",\"body\":\"    model=s.strip().lower()\\n    if not re.fullmatch(r'[a-z0-9][a-z0-9._-]{2,100}',model):return bad('model_id')\\n    return good({'model_id':model,'candidate_only':True,'subscription_used':False,'external_calls':0,'model_inference':False,'model_route_changed':False})\"},\"camofox\":{\"revision\":\"a2cd37a61a887b9f82125be046bb7e096e349610\",\"profile\":\"atlas\",\"tool\":\"msw_camofox_url_plan\",\"description\":\"Offline HTTPS URL review before operator browser testing; no browser launch or tab access.\",\"sample\":\"https://example.org/docs\",\"expected\":\"url_review\",\"body\":\"    try:p=urlsplit(s.strip());host=(p.hostname or '').lower()\\n    except ValueError:return bad('url')\\n    hostname_valid=bool(re.fullmatch(r'[a-z0-9][a-z0-9.-]{2,160}',host)) and '.' in host and not host.endswith(('.local','.internal','.test'))\\n    is_public_ip=True\\n    try:is_public_ip=ipaddress.ip_address(host).is_global\\n    except ValueError:pass\\n    valid=p.scheme=='https' and hostname_valid and is_public_ip and p.username is None and p.password is None and p.fragment=='' and p.port in (None,443)\\n    return good({'url_review':{'allowed':valid,'hostname':host if valid else None,'scheme':'https' if valid else None},'browser_opened':False,'tabs_accessed':0})\"},\"call-me\":{\"revision\":\"ad39680516e79988735eb71f7d56c0c277045697\",\"profile\":\"atlas\",\"tool\":\"msw_callme_e164_check\",\"description\":\"Offline E.164 phone formatting and call consent checklist, without dialing or SMS.\",\"sample\":\"+48221234567\",\"expected\":\"valid_e164\",\"body\":\"    p=s.strip()\\n    valid=bool(re.fullmatch(r'\\\\+[1-9][0-9]{7,14}',p))\\n    return good({'valid_e164':valid,'country_guess':'PL' if p.startswith('+48') else 'unspecified','masked_suffix':p[-3:] if valid else None,'call_consent_required':True,'dialed':False,'sms_sent':False,'paid_carrier_calls':0})\"},\"bubblewrap\":{\"revision\":\"e4bebe24b33aabd1680aec8409b6d79699b3a8d0\",\"profile\":\"atlas\",\"tool\":\"msw_bubblewrap_command_risk\",\"description\":\"Offline display-only command risk assessment; does not run bubblewrap, shell, or OS commands.\",\"sample\":\"ls -la\",\"expected\":\"risk\",\"body\":\"    c=s.strip()\\n    if not c:return bad('empty')\\n    bad_chars=any(x in c for x in (';', '|', '>', '<', '$(', '\\\\n', '&&', '||'))\\n    low=bool(re.fullmatch(r'(?:pwd|ls(?:\\\\s+-[A-Za-z]+)?|git\\\\s+status)',c))\\n    return good({'risk':'low_preview' if low and not bad_chars else 'requires_operator_review','command_text':c[:150],'sandbox_started':False,'command_executed':False,'approval_required':True})\"},\"agentplane\":{\"revision\":\"dc4662ad32bc8395fb6ae3f77af551698ce6f62f\",\"profile\":\"atlas\",\"tool\":\"msw_agentplane_workflow_draft\",\"description\":\"Draft a bounded local task sequence; no AgentPlane delegation, scheduling, or remote execution.\",\"sample\":\"Diagnoza -> kosztorys -> kontakt z klientem\",\"expected\":\"steps\",\"body\":\"    parts=[x.strip() for x in re.split(r'\\\\s*->\\\\s*|\\\\n',s) if x.strip()]\\n    if not parts or len(parts)>12:return bad('steps')\\n    return good({'steps':[{'step':i+1,'description':task[:180],'executed':False} for i,task in enumerate(parts)],'delegated':False,'remote_agents_started':0,'tasks_scheduled':0})\"}}")

SERVICE="srv-dbltdb9srm7s73ec0v00"
def note(event,name,**extra):
    print("MSWATLASFINAL10 "+event+" "+json.dumps(dict(name=name,**extra),ensure_ascii=True,sort_keys=True,separators=(",",":"))[:650],flush=True)

def get_legacy():
    source=Path(__file__).with_name("hermes_legacy_activate.py")
    if not source.is_file() or source.is_symlink():raise RuntimeError('legacy_source_missing')
    spec=importlib.util.spec_from_file_location('msw_final10_helpers',str(source))
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module

def code(d):
    tool=d['tool'];desc=d['description']
    return ("import json,re,math,hashlib,ipaddress\nfrom decimal import Decimal\nfrom urllib.parse import urlsplit\n"
        "def bad(code):return json.dumps({'ok':False,'error':code},sort_keys=True)\n"
        "def good(payload):return json.dumps(dict({'ok':True,'external_calls':0,'data_persisted':False},**payload),ensure_ascii=True,sort_keys=True)\n"
        "def handler(args,**_):\n"
        "    if type(args) is not dict or set(args)!={'text'} or type(args['text']) is not str:return bad('input')\n"
        "    s=args['text']\n"
        "    if len(s)>2000 or '\\x00' in s or any(ord(c)<32 and c not in '\\n\\r\\t' for c in s):return bad('bounds')\n"
        +d['body']+"\n"
        "def register(ctx):\n"
        "    schema={'name':"+repr(tool)+",'description':"+repr(desc)+",'parameters':{'type':'object','properties':{'text':{'type':'string','maxLength':2000}},'required':['text'],'additionalProperties':False}}\n"
        "    ctx.register_tool(name="+repr(tool)+",toolset='msw_atlas20_local',schema=schema,handler=handler)\n")

FIXTURE=r'''import importlib.util,json,sys,math,re,hashlib,ipaddress,os
from decimal import Decimal
from urllib.parse import urlsplit
from pathlib import Path
p=Path(sys.argv[1]);sample=sys.argv[2];expected=sys.argv[3]
def audit(event,args):
    if event.startswith(('socket.','subprocess.','sqlite3.')) or event in ('os.system','os.fork','os.exec','os.posix_spawn','os.rename','os.remove','os.mkdir'):
        raise PermissionError('offline_fixture')
    if event=='open' and len(args)>2 and isinstance(args[2],int) and args[2]&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND):
        raise PermissionError('write_fixture')
sys.addaudithook(audit)
spec=importlib.util.spec_from_file_location('msw_final10_fixture',p)
module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module;spec.loader.exec_module(module)
class Context:
    def register_tool(self,**params):self.tool=params
ctx=Context();module.register(ctx)
handler=ctx.tool['handler']
out=json.loads(handler({'text':sample}))
assert out.get('ok') is True and expected in out and out['external_calls']==0 and out['data_persisted'] is False
assert ctx.tool['schema']['parameters']['additionalProperties'] is False
assert not json.loads(handler({'unexpected':'value'}))['ok']
assert not json.loads(handler({'text':'X'*2001}))['ok']
assert not json.loads(handler({'text':'X'+chr(0)+'Y'}))['ok']
print('MSWATLASFINAL10_FIXTURE_PASS')
'''

def activate_one(name,d,legacy):
    from hermes_yaml import safe_load,roundtrip_yaml
    from pm.plugins_state import read_home_selection
    from tools.plugin_guard import scan_plugin,PLUGIN_SCANNER_VERSION
    state=BASE/("msw-atlas-final10-"+name+"-20261214-r1")
    state.mkdir(mode=0o700,exist_ok=True)
    if not legacy.pdir(state) or state.stat().st_uid!=os.geteuid() or state.stat().st_mode&0o077:
        return note('HOLD',name,reason='state_path')
    with os.fdopen(os.open(state/'lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600),'w') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if (state/'receipt.json').exists():
            return note('DONE',name,reason='existing_receipt')
        plugins=HOME/'plugins';cfg=HOME/'config.yaml';metadata=plugins/'.install-metadata.json';dest=plugins/name
        if not legacy.pdir(HOME) or not legacy.pdir(BASE) or not legacy.pdir(plugins):
            return note('HOLD',name,reason='profile_paths')
        before=legacy.safe_bytes(cfg);metaraw=legacy.safe_bytes(metadata)
        target_cfg=safe_load(before)
        if not isinstance(target_cfg,dict) or not isinstance(target_cfg.get('plugins'),dict):
            return note('HOLD',name,reason='config')
        ps=target_cfg['plugins'];enabled=list(ps.get('enabled') or [])
        disabled=set(ps.get('disabled') or [])|set(ps.get('disabled_by_update') or [])
        entries=ps.get('entries') or {};meta=json.loads(metaraw.decode('utf-8-sig'))
        if not {'msw-control','msw-server-agents'}.issubset(set(enabled)):
            return note('HOLD',name,reason='required_controls')
        if name in enabled or name in disabled or name in entries or name in meta or os.path.lexists(dest):
            return note('HOLD',name,reason='owner_or_existing_setting')
        if re.search(rb'(?im)^\s*scan_on_install:\s*(?:false|no|off|0)\b',before):
            return note('HOLD',name,reason='scanner_disabled')
        source=ATLAS/'profiles'/d['profile']/'plugins'/name
        if not legacy.pdir(source):
            return note('HOLD',name,reason='source_missing')
        sourcerec=json.loads(legacy.safe_bytes(source.parent/'.install-metadata.json').decode('utf-8-sig')).get(name,{})
        rev=d['revision']
        if sourcerec.get('revision')!=rev or sourcerec.get('pinned') is not True or sourcerec.get('allow_removed'):
            return note('HOLD',name,reason='source_pin')
        receipts=[json.loads(line) for line in legacy.safe_bytes(ATLAS/'receipts.jsonl').decode().splitlines() if line.strip()]
        if not any(x.get('plugin')==name and x.get('revision')==rev and x.get('status')=='VERIFIED' for x in receipts):
            return note('HOLD',name,reason='verified_receipt_missing')
        source_scan=scan_plugin(source)
        if source_scan.verdict!='safe':
            # The original CUA source contains auto-installation and shell
            # operations. Never execute, import, copy or enable that code.
            # Only a completely independent, no-network manual preview may
            # be admitted. Gate the *entire* warning set by exact IDs and
            # pinned revision; any new warning or dangerous verdict holds.
            warnings=sorted(set(str(getattr(f,'pattern_id','unknown')) for f in getattr(source_scan,'findings',[])))
            permitted={'git_config_global','unpinned_pip_install','git_clone','curl_pipe_shell'}
            safe_cua_preview=(name=='cua-spaces' and source_scan.verdict=='caution'
                and d['revision']=='82bb8d31517d2d1b8f1ef7f64701558dcac8aea9'
                and bool(warnings) and set(warnings).issubset(permitted)
                and d['tool']=='msw_cua_spaces_manual_plan')
            note('SOURCE_SCAN',name,verdict=str(source_scan.verdict)[:24],pattern_ids=warnings[:24],
                 original_execution_permitted=False,independent_preview_only=safe_cua_preview)
            if not safe_cua_preview:
                return note('HOLD',name,reason='source_scanner')
        for other in plugins.iterdir():
            if not legacy.pdir(other):continue
            for mp in (other/'plugin.yaml',other/'plugin.json'):
                if not mp.is_file() or mp.is_symlink():continue
                try:record=safe_load(legacy.safe_bytes(mp))
                except (ValueError,OSError):continue
                if isinstance(record,dict) and (record.get('name')==name or d['tool'] in (record.get('provides_tools') or [])):
                    return note('HOLD',name,reason='manifest_collision')
        raw=code(d)
        stage=Path(tempfile.mkdtemp(prefix='stage-',dir=state))/name
        stage.mkdir(mode=0o700)
        manifest=dict(name=name,label='MSW '+name+' offline',version='1.0.0+msw.1',
          description=d['description'],kind='standalone',manifest_version=1,
          requires_hermes='>=0.23.0',provides_tools=[d['tool']],
          provides_hooks=[],capabilities=[])
        (stage/'plugin.yaml').write_text(json.dumps(manifest,ensure_ascii=True,sort_keys=True)+'\n')
        (stage/'__init__.py').write_text(raw)
        (stage/'MSW_MODIFICATIONS.md').write_text('Independent reduced offline MSW adapter; pinned original remains isolated at '+rev+'. No external calls, hooks, browsing, TTS, phone, messaging, customer changes or payments.\n')
        compile(raw,'__init__.py','exec')
        if scan_plugin(stage).verdict!='safe':
            return note('HOLD',name,reason='adapter_scanner')
        stage_hash=legacy.digest_folder(stage)
        localrec=dict(sourcerec)
        localrec.update(msw_local_variant='final10-manual-20261214-r1',msw_upstream_revision=rev,msw_tree_sha256=stage_hash)
        prior=legacy.STATE
        try:
            legacy.STATE=state
            loaded,reason,count=legacy.test(name,stage,localrec)
        finally:legacy.STATE=prior
        if not loaded or count!=1:
            return note('HOLD',name,reason='isolated_registration',registered=count,detail=str(reason)[:65])
        env={'PATH':str(VENV.parent)+':/usr/local/bin:/usr/bin:/bin',
            'HOME':str(state),'HERMES_HOME':str(state),'LANG':'C.UTF-8','NO_COLOR':'1',
            'PYTHONDONTWRITEBYTECODE':'1','PYTHONNOUSERSITE':'1','HERMES_ENABLE_PROJECT_PLUGINS':'0'}
        p=subprocess.run([str(VENV),'-I','-B','-u','-c',FIXTURE,str(stage/'__init__.py'),
                        d['sample'],d['expected']],cwd=state,env=env,
                        stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=27)
        if p.returncode!=0 or b'MSWATLASFINAL10_FIXTURE_PASS' not in p.stdout:
            return note('HOLD',name,reason='offline_fixture',returncode=p.returncode)
        if cfg.read_bytes()!=before or metadata.read_bytes()!=metaraw or os.path.lexists(dest) or legacy.digest_folder(stage)!=stage_hash:
            return note('HOLD',name,reason='concurrent_settings_change')
        target=roundtrip_yaml().load(before.decode('utf-8-sig'));expected=copy.deepcopy(target_cfg)
        for obj in (target,expected):
            obj['plugins']['enabled']=enabled+[name]
            if obj['plugins'].get('entries') is None:obj['plugins']['entries']={}
            obj['plugins']['entries'][name]={'granted_capabilities':[],'allow_tool_override':False}
        buf=io.StringIO();roundtrip_yaml().dump(target,buf);after=buf.getvalue().encode()
        if safe_load(after)!=expected:return note('HOLD',name,reason='config_roundtrip')
        newmeta=dict(meta);newmeta[name]=localrec
        newmeta_bytes=json.dumps(newmeta,ensure_ascii=False,sort_keys=True).encode()
        note('TEST_PASS',name,registered=1,offline_fixture='PASS',scanner=PLUGIN_SCANNER_VERSION)
        installed=False
        try:
            if cfg.read_bytes()!=before or metadata.read_bytes()!=metaraw or os.path.lexists(dest):
                raise ValueError('concurrent')
            os.rename(stage,dest);installed=True
            legacy.atomic(metadata,newmeta_bytes,metaraw);legacy.atomic(cfg,after,before)
            selection=read_home_selection(HOME).get('plugins',{})
            if name not in (selection.get('enabled') or []) or safe_load(cfg.read_bytes())!=expected or json.loads(metadata.read_text())!=newmeta or legacy.digest_folder(dest)!=stage_hash:
                raise ValueError('readback')
            with (state/'receipt.json').open('x') as out:
                json.dump({'name':name,'state':'configured_enabled','registered':1,'readback':'OK',
                    'variant':'restricted_local_only','revision':rev},out,sort_keys=True)
            note('PRODUCTION_ENABLED',name,registered=1,readback='OK',mode='restricted_local_only')
        except Exception as exc:
            try:
                if cfg.read_bytes()==after:legacy.atomic(cfg,before,after)
                if metadata.read_bytes()==newmeta_bytes:legacy.atomic(metadata,metaraw,newmeta_bytes)
                if installed and cfg.read_bytes()==before and metadata.read_bytes()==metaraw and legacy.digest_folder(dest)==stage_hash:
                    os.rename(dest,state/'rolled_back')
                note('ROLLBACK',name,reason=type(exc).__name__)
            except Exception:
                note('HOLD',name,reason='rollback_requires_review')

def main():
    if os.getenv('RENDER_SERVICE_ID')!=SERVICE:return
    os.umask(0o077)
    legacy=get_legacy()
    for name,d in DATA.items():
        try:activate_one(name,d,legacy)
        except Exception as exc:note('HOLD',name,reason=type(exc).__name__)

if __name__=='__main__':main()
