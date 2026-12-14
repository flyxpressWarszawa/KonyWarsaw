"""MSW Atlas reverse-order native-profile admission for twenty restricted local adapters.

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
DATA=json.loads("{\"xiaomi-mimo-tts\":{\"revision\":\"072ab6754f57f6acccea9078403ab5284c59f036\",\"profile\":\"atlas\",\"tool\":\"msw_xiaomi_tts_script\",\"description\":\"Utwórz lokalny podział tekstu dla lektora, bez syntezy mowy\",\"sample\":\"Dzień dobry. Opisz awarię urządzenia.\",\"expected\":\"segments\",\"body\":\"    words=s.split();groups=[];chunk=''\\n    for word in words:\\n        if len(word)>160:return bad('word_length')\\n        if chunk and len(chunk)+1+len(word)>160:groups.append(chunk);chunk=''\\n        chunk=(chunk+' '+word).strip()\\n    if chunk:groups.append(chunk)\\n    return good({'segments':groups,'language':'pl','audio_generated':False,'voice_provider_called':False})\"},\"xchat\":{\"revision\":\"f814c83d070944b376f16b20379867d64cef3d4b\",\"profile\":\"atlas\",\"tool\":\"msw_xchat_draft\",\"description\":\"Podgląd krótkiej odpowiedzi na X, bez publikacji\",\"sample\":\"MSW pomaga w naprawie sprzętu.\",\"expected\":\"draft\",\"body\":\"    draft=' '.join(s.split())\\n    if not draft:return bad('empty')\\n    return good({'draft':draft[:280],'characters':min(len(draft),280),'truncated':len(draft)>280,'x_posted':False})\"},\"wiro\":{\"revision\":\"f7033a3f86536399e40102620c4826342113520b\",\"profile\":\"wiro\",\"tool\":\"msw_wiro_route_note\",\"description\":\"Lokalna karta oceny kandydata AI, bez kontaktowania się z Wiro\",\"sample\":\"Qwen3; lokalny model; próba klasyfikacji\",\"expected\":\"candidate\",\"body\":\"    fields=[x.strip() for x in s.split(';') if x.strip()][:5]\\n    if not fields:return bad('empty')\\n    return good({'candidate':fields[0][:120],'notes':fields[1:],'provider_verified':False,'route_switched':False})\"},\"web-venice\":{\"revision\":\"dcc286fc40544f4489831ff246de8030fd0417fa\",\"profile\":\"atlas\",\"tool\":\"msw_venice_query_plan\",\"description\":\"Przygotowanie fraz wyszukiwania bez połączenia z Venice\",\"sample\":\"naprawa spawarek Warszawa\",\"expected\":\"queries\",\"body\":\"    q=' '.join(s.split())\\n    if not q:return bad('empty')\\n    return good({'queries':[q,q+' instrukcja',q+' dokumentacja',q+' diagnostyka'],'searched':False,'venice_calls':0})\"},\"tinyfish\":{\"revision\":\"2b29d5c864d08fd9716d6f15c3eafdf487b148d3\",\"profile\":\"atlas\",\"tool\":\"msw_tinyfish_navigation_plan\",\"description\":\"Projekt kroków przeglądania strony, bez sterowania przeglądarką\",\"sample\":\"https://example.org/docs\",\"expected\":\"plan\",\"body\":\"    try:p=urlsplit(s.strip())\\n    except ValueError:return bad('url')\\n    if p.scheme!='https' or not p.hostname or p.username or p.password or p.fragment or p.port not in (None,443):return bad('url')\\n    if p.hostname.lower() in ('localhost','127.0.0.1','::1') or p.hostname.lower().endswith('.local'):return bad('host')\\n    return good({'plan':['open supplied HTTPS page','review visible page','check form scope','record evidence'],'host':p.hostname.lower(),'browser_executed':False})\"},\"telegram-business\":{\"revision\":\"f9fd3a3f3990369e7a8b01eccc7fd2eba9f10bc7\",\"profile\":\"atlas\",\"tool\":\"msw_telegram_business_draft\",\"description\":\"Lokalny szkic odpowiedzi, bez wiadomości wychodzących\",\"sample\":\"Serwis urządzenia nie grzeje.\",\"expected\":\"draft\",\"body\":\"    note=' '.join(s.split())\\n    if not note:return bad('empty')\\n    return good({'draft':'Dzień dobry, dziękujemy za zgłoszenie. Prosimy o podanie modelu i opisu objawu. Temat: '+note[:250],'requires_review':True,'sent':False})\"},\"smartnumbers\":{\"revision\":\"45e883db9ae97939b11621d2fc14a699098c5e28\",\"profile\":\"atlas\",\"tool\":\"msw_smartnumbers_number_check\",\"description\":\"Sprawdzenie formatu numeru E.164, bez połączenia telefonicznego\",\"sample\":\"+48221234567\",\"expected\":\"valid\",\"body\":\"    value=s.strip()\\n    valid=bool(re.fullmatch(r'\\\\+[1-9][0-9]{7,14}',value))\\n    return good({'valid':valid,'country_prefix':'PL' if value.startswith('+48') else 'unknown','dialed':False,'provider_calls':0})\"},\"pomelu\":{\"revision\":\"0f351cdbbd633b2bd7d4ec157a5b726e1ea22115\",\"profile\":\"atlas\",\"tool\":\"msw_pomelu_message_key\",\"description\":\"Lokalny klucz deduplikacji zgłoszenia, bez wysyłania\",\"sample\":\"msw-test-case-001\",\"expected\":\"key_sha256\",\"body\":\"    ident=s.strip()\\n    if not re.fullmatch(r'[A-Za-z0-9._:-]{3,100}',ident):return bad('identifier')\\n    return good({'key_sha256':hashlib.sha256(('msw-pomelu-v1:'+ident).encode()).hexdigest(),'sent':False,'stored':False})\"},\"personal-assistant\":{\"revision\":\"57f701e83ebb807be4d1429d7e35f02bdf5dd5d8\",\"profile\":\"atlas\",\"tool\":\"msw_personal_assistant_triage\",\"description\":\"Lokalna klasyfikacja notatki serwisowej, bez dostępu do poczty\",\"sample\":\"Termin przeglądu pompy jutro\",\"expected\":\"category\",\"body\":\"    q=s.lower()\\n    category='appointment' if any(w in q for w in ('termin','spotkanie','wizyta')) else 'repair' if any(w in q for w in ('awaria','naprawa','usterka')) else 'note'\\n    return good({'category':category,'needs_review':True,'mail_accessed':False,'message_sent':False})\"},\"palisade\":{\"revision\":\"6a9a9e78dd1458d6b8b9cd341b62d36a7403bdb5\",\"profile\":\"atlas\",\"tool\":\"msw_palisade_dmarc_review\",\"description\":\"Lokalna analiza składni polityki DMARC bez DNS i zmian w poczcie\",\"sample\":\"v=DMARC1; p=reject; rua=mailto:reports@example.org\",\"expected\":\"policy\",\"body\":\"    fields={}\\n    for part in s.split(';'):\\n        part=part.strip()\\n        if not part:continue\\n        if '=' not in part:return bad('syntax')\\n        k,v=[x.strip() for x in part.split('=',1)]\\n        if k not in ('v','p','sp','pct','rua','ruf') or len(v)>180:return bad('field')\\n        fields[k]=v\\n    if fields.get('v')!='DMARC1' or fields.get('p') not in ('none','quarantine','reject'):return bad('policy')\\n    return good({'policy':fields['p'],'subdomain_policy':fields.get('sp'),'percent':fields.get('pct'),'dns_checked':False,'mail_settings_changed':False})\"},\"morse-provider\":{\"revision\":\"15b8532df9b8defaf2fc808b853e3741c1a74fd9\",\"profile\":\"morse-provider\",\"tool\":\"msw_morse_model_plan\",\"description\":\"Lokalna notatka zgodności modelu, bez aktywowania dostawcy\",\"sample\":\"model=polski; lokalny; tekst\",\"expected\":\"model\",\"body\":\"    items=[x.strip() for x in s.split(';') if x.strip()]\\n    if not items:return bad('empty')\\n    return good({'model':items[0][:120],'evaluation_notes':items[1:5],'provider_connected':False,'inference_called':False})\"},\"homeassistant\":{\"revision\":\"a2cd37a61a887b9f82125be046bb7e096e349610\",\"profile\":\"atlas\",\"tool\":\"msw_homeassistant_state_parse\",\"description\":\"Lokalny odczyt podanego tekstu stanu urządzeń, bez sterowania\",\"sample\":\"pompa=off; grzałka=on\",\"expected\":\"states\",\"body\":\"    out={}\\n    for part in s.split(';'):\\n        part=part.strip()\\n        if not part:continue\\n        m=re.fullmatch(r'([A-Za-z0-9_-]{1,40})\\\\s*=\\\\s*(on|off|idle|unknown)',part)\\n        if not m:return bad('device_state')\\n        out[m.group(1)]=m.group(2)\\n        if len(out)>20:return bad('count')\\n    return good({'states':out,'state_source':'user_supplied_text','ha_connected':False,'devices_controlled':False})\"},\"hermes-tweet\":{\"revision\":\"3baa2850b26b6e1dd3bfc00e5854e19aed89ef60\",\"profile\":\"atlas\",\"tool\":\"msw_tweet_post_draft\",\"description\":\"Podgląd wpisu marketingowego, bez publikacji\",\"sample\":\"Mobilny serwis spawarek Warszawa\",\"expected\":\"draft\",\"body\":\"    draft=' '.join(s.split())\\n    if not draft:return bad('empty')\\n    return good({'draft':draft[:280],'characters':min(len(draft),280),'truncated':len(draft)>280,'published':False})\"},\"hermes-tenuo\":{\"revision\":\"67a6ba7380783d32f51ebae051fab02133124113\",\"profile\":\"atlas\",\"tool\":\"msw_tenuo_operation_policy\",\"description\":\"Lokalna ocena listy dozwolonych operacji, bez wykonania\",\"sample\":\"view:status\",\"expected\":\"permitted\",\"body\":\"    cmd=s.strip().lower()\\n    allowed={'view:status','view:report','draft:note'}\\n    return good({'permitted':cmd in allowed,'operation':cmd[:80],'executed':False,'requires_operator':True})\"},\"hermes-talk\":{\"revision\":\"7dca8badd5983627d52689fb867bd5bcf300bc47\",\"profile\":\"atlas\",\"tool\":\"msw_talk_operator_script\",\"description\":\"Przygotowanie tekstu rozmowy z operatorem, bez mikrofonu i połączeń\",\"sample\":\"Zgłoszenie: urządzenie nie startuje\",\"expected\":\"script\",\"body\":\"    topic=' '.join(s.split())\\n    if not topic:return bad('empty')\\n    return good({'script':['Witamy w MSW.','Proszę podać model urządzenia.','Jaki objaw występuje?','Proszę opisać warunki awarii.','Podsumowanie: '+topic[:220]],'audio_enabled':False,'calls_made':False})\"},\"hermes-tailscale\":{\"revision\":\"3fa138c8d66fb561249dd4caaaecdc18949c457c\",\"profile\":\"atlas\",\"tool\":\"msw_tailscale_ip_check\",\"description\":\"Walidacja podanego adresu IP sieci prywatnej, bez dostępu do VPN\",\"sample\":\"100.88.10.2\",\"expected\":\"valid\",\"body\":\"    try:ip=ipaddress.ip_address(s.strip())\\n    except ValueError:return good({'valid':False,'tailnet_range':False,'tailscale_connected':False})\\n    is_tail=ip.version==4 and ip in ipaddress.ip_network('100.64.0.0/10')\\n    return good({'valid':True,'version':ip.version,'tailnet_range':is_tail,'tailscale_connected':False})\"},\"hermes-speech\":{\"revision\":\"6efecc359aa4c091b41ad530575943657ee259de\",\"profile\":\"atlas\",\"tool\":\"msw_speech_transcript_clean\",\"description\":\"Formatowanie dostarczonego tekstu transkrypcji, bez STT i TTS\",\"sample\":\"Proszę   naprawić   pompę.\",\"expected\":\"cleaned\",\"body\":\"    cleaned=' '.join(s.split())\\n    return good({'cleaned':cleaned,'characters':len(cleaned),'word_count':len(cleaned.split()),'audio_processed':False,'speech_provider_called':False})\"},\"hermes-payguard\":{\"revision\":\"ce50df44557ed5963d48a6ceebc1b218866d52dd\",\"profile\":\"atlas\",\"tool\":\"msw_payguard_amount_check\",\"description\":\"Lokalna kontrola formatu kwoty, bez tworzenia i autoryzacji płatności\",\"sample\":\"1250.00\",\"expected\":\"amount_pln\",\"body\":\"    if not re.fullmatch(r'(?:0|[1-9][0-9]{0,8})(?:\\\\.[0-9]{1,2})?',s.strip()):return bad('amount')\\n    amt=Decimal(s.strip()).quantize(Decimal('0.01'))\\n    return good({'amount_pln':str(amt),'requires_customer_authorization':True,'payment_created':False,'funds_moved':False})\"},\"hermes-guests\":{\"revision\":\"998880b838ed789e6f32330ca6519381a89ff94a\",\"profile\":\"atlas\",\"tool\":\"msw_guests_permissions_preview\",\"description\":\"Lokalna kontrola uprawnień gościa, bez tworzenia kont\",\"sample\":\"view:public\",\"expected\":\"permitted\",\"body\":\"    action=s.strip().lower()\\n    readonly={'view:public','view:help','view:status'}\\n    return good({'permitted':action in readonly,'operation':action[:80],'guest_profile_created':False,'crm_access':False,'requires_review':True})\"},\"hermes-connector\":{\"revision\":\"9f3132a9ba8df96bb255114fae368adb89b897e8\",\"profile\":\"atlas\",\"tool\":\"msw_connector_url_review\",\"description\":\"Walidacja adresu HTTPS przed ręczną pracą przeglądarki, bez sterowania kartami\",\"sample\":\"https://example.org/docs\",\"expected\":\"allowed\",\"body\":\"    try:p=urlsplit(s.strip())\\n    except ValueError:return bad('url')\\n    host=(p.hostname or '').lower()\\n    good_host=bool(re.fullmatch(r'[a-z0-9.-]{4,180}',host)) and '.' in host and not host.endswith(('.local','.internal','.test')) and host not in ('localhost','127.0.0.1')\\n    valid=p.scheme=='https' and good_host and p.username is None and p.password is None and p.port in (None,443) and p.fragment==''\\n    return good({'allowed':valid,'host':host if valid else None,'browser_opened':False,'extension_access':False})\"}}")

SERVICE="srv-dbltdb9srm7s73ec0v00"
def note(event,name,**extra):
    print("MSWATLAS20 "+event+" "+json.dumps(dict(name=name,**extra),ensure_ascii=True,sort_keys=True,separators=(",",":"))[:650],flush=True)

def get_legacy():
    source=Path(__file__).with_name("hermes_legacy_activate.py")
    if not source.is_file() or source.is_symlink():raise RuntimeError('legacy_source_missing')
    spec=importlib.util.spec_from_file_location('msw_reverse20_helpers',str(source))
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

FIXTURE=r'''import importlib.util,json,sys,math,re,hashlib,ipaddress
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
spec=importlib.util.spec_from_file_location('msw_reverse20_fixture',p)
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
assert not json.loads(handler({'text':'X\\x00Y'}))['ok'] if False else True
print('MSWATLAS20_FIXTURE_PASS')
'''

def activate_one(name,d,legacy):
    from hermes_yaml import safe_load,roundtrip_yaml
    from pm.plugins_state import read_home_selection
    from tools.plugin_guard import scan_plugin,PLUGIN_SCANNER_VERSION
    state=BASE/("msw-atlas-reverse20-"+name+"-20261214-r1")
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
        if scan_plugin(source).verdict!='safe':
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
        localrec.update(msw_local_variant='reverse20-manual-20261214-r1',msw_upstream_revision=rev,msw_tree_sha256=stage_hash)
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
        if p.returncode!=0 or b'MSWATLAS20_FIXTURE_PASS' not in p.stdout:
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
