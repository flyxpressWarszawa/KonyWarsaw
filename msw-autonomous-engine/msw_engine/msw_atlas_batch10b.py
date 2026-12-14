"""MSW Atlas batch of ten *reduced* manual local compatibility adapters.

Original pinned Atlas plugin trees remain isolated and untouched.
No payments, network calls, hidden hooks, model switching or message sending.
This file does NOT claim native activation of the full upstream integrations.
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
BASE=Path("/var/data/msw-hermes")
HOME=BASE/"home"
ATLAS=BASE/"atlas-20261214-a2"
VENV=BASE/"envs/v0.23.0-2bd378ed1b8d/bin/python"
SERVICE="srv-dbltdb9srm7s73ec0v00"
DATA=json.loads("{\"blender\":{\"revision\":\"80025332933bf84fb3c7b68f369d9fe59a771e98\",\"tool\":\"msw_blender_scene_plan\",\"description\":\"Manual offline 3D scene plan, not actual Blender rendering.\",\"properties\":{\"objects\":{\"type\":\"array\",\"items\":{\"type\":\"object\"},\"maxItems\":12}},\"required\":[\"objects\"],\"sample\":{\"objects\":[{\"type\":\"cube\",\"width\":2,\"height\":3,\"depth\":4},{\"type\":\"sphere\",\"radius\":1}]},\"expected\":\"object_count\",\"body\":\"    objects=args['objects']\\n    if type(objects) is not list or len(objects)>12:return bad('bounds')\\n    out=[]; volume=0.0\\n    for item in objects:\\n        if type(item) is not dict or item.get('type') not in ('cube','sphere','cylinder'):return bad('shape')\\n        shape=item['type']\\n        def dim(k):return item.get(k)\\n        keys={'cube':('width','height','depth'),'sphere':('radius',),'cylinder':('radius','height')}[shape]\\n        if set(item)!=(set(keys)|{'type'}) or any(type(dim(k)) not in (int,float) or not math.isfinite(dim(k)) or not 0.01<=dim(k)<=1000 for k in keys):return bad('dimensions')\\n        if shape=='cube':v=dim('width')*dim('height')*dim('depth')\\n        elif shape=='sphere':v=4*math.pi*dim('radius')**3/3\\n        else:v=math.pi*dim('radius')**2*dim('height')\\n        volume+=v\\n        out.append({'type':shape,'volume_m3':round(v,5)})\\n    return result({'object_count':len(out),'primitives':out,'estimated_total_volume_m3':round(volume,4),'blender_executed':False})\"},\"meshy\":{\"revision\":\"e4bebe24b33aabd1680aec8409b6d79699b3a8d0\",\"tool\":\"msw_meshy_3d_brief\",\"description\":\"Manual 3D asset brief without calling Meshy or generating 3D files.\",\"properties\":{\"subject\":{\"type\":\"string\",\"maxLength\":200},\"material\":{\"type\":\"string\",\"enum\":[\"steel\",\"wood\",\"plastic\",\"stone\"]},\"view\":{\"type\":\"string\",\"enum\":[\"front\",\"isometric\",\"top\"]}},\"required\":[\"subject\",\"material\",\"view\"],\"sample\":{\"subject\":\"zamek drzwiowy\",\"material\":\"steel\",\"view\":\"isometric\"},\"expected\":\"brief\",\"body\":\"    subject=args['subject']; material=args['material']; view=args['view']\\n    if type(subject) is not str or len(subject)>200 or not subject.strip() or any(ord(c)<32 for c in subject):return bad('subject')\\n    if material not in ('steel','wood','plastic','stone') or view not in ('front','isometric','top'):return bad('option')\\n    return result({'brief':{'subject':subject.strip(),'material':material,'view':view,'background':'neutral','scale_reference':'required','modeling_notes':['single object','realistic proportions','no branding']},'mesh_generated':False})\"},\"snyk\":{\"revision\":\"abec9e822a23089943dd1d476a104bf746f19f86\",\"tool\":\"msw_snyk_dep_inventory\",\"description\":\"Offline dependency manifest inventory only; no Snyk vulnerability database lookup.\",\"properties\":{\"format\":{\"type\":\"string\",\"enum\":[\"requirements\",\"package-json\"]},\"content\":{\"type\":\"string\",\"maxLength\":12000}},\"required\":[\"format\",\"content\"],\"sample\":{\"format\":\"requirements\",\"content\":\"requests==2.32.3\\nflask>=3.0\"},\"expected\":\"dependencies\",\"body\":\"    fmt=args['format']; s=args['content']\\n    if fmt not in ('requirements','package-json') or type(s) is not str or len(s)>12000:return bad('input')\\n    entries=[]\\n    if fmt=='requirements':\\n        for line in s.splitlines():\\n            line=line.strip()\\n            if not line or line.startswith('#'):continue\\n            if len(line)>180 or line.startswith(('-','git+','http:','https:','file:')):return bad('unsupported_directive')\\n            m=re.fullmatch(r'([A-Za-z0-9][A-Za-z0-9_.-]{0,80})(?:\\\\[[A-Za-z0-9_,.-]{1,60}\\\\])?\\\\s*(==|~=|>=|<=|>|<)?\\\\s*([A-Za-z0-9_.+-]{0,60})',line)\\n            if not m:return bad('requirement')\\n            entries.append({'name':m.group(1).lower(),'specifier':(m.group(2) or '')+(m.group(3) or '')})\\n    else:\\n        try: d=json.loads(s)\\n        except (ValueError,TypeError):return bad('json')\\n        if type(d) is not dict:return bad('json')\\n        for category in ('dependencies','devDependencies'):\\n            deps=d.get(category,{})\\n            if type(deps) is not dict:return bad('dependencies')\\n            for k,v in deps.items():\\n                if type(k) is not str or type(v) is not str or len(k)>90 or len(v)>100:return bad('dependency')\\n                entries.append({'name':k,'specifier':v,'category':category})\\n    if len(entries)>100:return bad('count')\\n    names=[e['name'] for e in entries]\\n    return result({'dependencies':entries,'count':len(entries),'duplicate_names':sorted(set(x for x in names if names.count(x)>1)),'vulnerabilities_checked':False,'snyk_api_calls':0})\"},\"tavily-plugin\":{\"revision\":\"ac556341056dc903988f63d627d595e468f1cfa9\",\"tool\":\"msw_tavily_query_builder\",\"description\":\"Local research query planner, no external Tavily call.\",\"properties\":{\"topic\":{\"type\":\"string\",\"maxLength\":200},\"location\":{\"type\":\"string\",\"maxLength\":120}},\"required\":[\"topic\",\"location\"],\"sample\":{\"topic\":\"serwis spawarek\",\"location\":\"Warszawa\"},\"expected\":\"queries\",\"body\":\"    topic=args['topic']; location=args['location']\\n    if any(type(s) is not str or not s.strip() or len(s)>limit or any(ord(c)<32 for c in s) for s,limit in ((topic,200),(location,120))):return bad('bounds')\\n    a=topic.strip();b=location.strip()\\n    return result({'queries':[a+' '+b,a+' typowe usterki '+b,a+' poradnik diagnostyka',a+' normy i dokumentacja techniczna'],'search_executed':False,'tavily_api_calls':0})\"},\"web-search-plus\":{\"revision\":\"4c74a1f769ec7fff6a9e4c36c25c251a0c2b4461\",\"tool\":\"msw_websearch_source_plan\",\"description\":\"Manual source checklist and URL validation; no web search execution.\",\"properties\":{\"question\":{\"type\":\"string\",\"maxLength\":250},\"urls\":{\"type\":\"array\",\"items\":{\"type\":\"string\",\"maxLength\":350},\"maxItems\":10}},\"required\":[\"question\",\"urls\"],\"sample\":{\"question\":\"Naprawa falownika\",\"urls\":[\"https://example.org/docs\"]},\"expected\":\"sources\",\"body\":\"    question=args['question']; urls=args['urls']\\n    if type(question) is not str or not question.strip() or len(question)>250 or type(urls) is not list or len(urls)>10:return bad('bounds')\\n    out=[]\\n    for u in urls:\\n        if type(u) is not str or len(u)>350:return bad('url')\\n        p=urlsplit(u)\\n        if p.scheme!='https' or not p.hostname or p.username or p.password or p.port not in (None,443) or p.fragment or re.search(r'\\\\s|[<>\\\"{}]',u):return bad('url')\\n        out.append({'host':p.hostname.lower(),'url':u,'verified':False})\\n    return result({'question':question.strip(),'sources':out,'research_checklist':['publication date','source author','official documentation','contradictory claims'],'searched':False})\"},\"langfuse\":{\"revision\":\"a42a3b2208a9ea3ab20e9a48b9878ed18a51f9d2\",\"tool\":\"msw_langfuse_trace_counts\",\"description\":\"Offline aggregate counts over sanitized events; no Langfuse export.\",\"properties\":{\"events\":{\"type\":\"array\",\"items\":{\"type\":\"object\"},\"maxItems\":80}},\"required\":[\"events\"],\"sample\":{\"events\":[{\"kind\":\"tool\",\"status\":\"ok\",\"duration_ms\":25},{\"kind\":\"model\",\"status\":\"error\",\"duration_ms\":70}]},\"expected\":\"counts\",\"body\":\"    events=args['events']\\n    if type(events) is not list or len(events)>80:return bad('bounds')\\n    counts={}; total=0;failed=0\\n    for e in events:\\n        if type(e) is not dict or set(e)!={'kind','status','duration_ms'} or e['kind'] not in ('tool','model','step') or e['status'] not in ('ok','error') or type(e['duration_ms']) is not int or not 0<=e['duration_ms']<=300000:return bad('event')\\n        counts[e['kind']]=counts.get(e['kind'],0)+1\\n        total+=e['duration_ms'];failed+=e['status']=='error'\\n    return result({'counts':counts,'events_count':len(events),'failed':failed,'total_duration_ms':total,'average_duration_ms':round(total/len(events),2) if events else 0,'langfuse_export':False})\"},\"hermes_otel\":{\"revision\":\"e23f1d21d8c4d6898ec2bc295fd4fc63d02378f8\",\"tool\":\"msw_otel_latency_summary\",\"description\":\"Compute local latency statistics without OTEL hooks or external export.\",\"properties\":{\"latencies_ms\":{\"type\":\"array\",\"items\":{\"type\":\"integer\",\"minimum\":0,\"maximum\":300000},\"maxItems\":200}},\"required\":[\"latencies_ms\"],\"sample\":{\"latencies_ms\":[10,20,30,40]},\"expected\":\"p95_ms\",\"body\":\"    arr=args['latencies_ms']\\n    if type(arr) is not list or len(arr)>200 or any(type(x) is not int or not 0<=x<=300000 for x in arr):return bad('values')\\n    if not arr:return result({'count':0,'p95_ms':None,'mean_ms':None,'maximum_ms':None,'otel_export':False})\\n    a=sorted(arr); ix=max(0,math.ceil(.95*len(a))-1)\\n    return result({'count':len(a),'p95_ms':a[ix],'mean_ms':round(sum(a)/len(a),2),'maximum_ms':a[-1],'otel_export':False})\"},\"hermes-model-switcher\":{\"revision\":\"5364fabb0ac6f0bb4d65f765394c007af1f2b636\",\"tool\":\"msw_model_route_preview\",\"description\":\"Offline comparison of allowed local model candidates, no model switching.\",\"properties\":{\"candidates\":{\"type\":\"array\",\"items\":{\"type\":\"object\"},\"maxItems\":12}},\"required\":[\"candidates\"],\"sample\":{\"candidates\":[{\"id\":\"qwen-local\",\"context\":8000,\"local\":true},{\"id\":\"remote\",\"context\":10000,\"local\":false}]},\"expected\":\"eligible\",\"body\":\"    arr=args['candidates']\\n    if type(arr) is not list or len(arr)>12:return bad('bounds')\\n    valid=[]\\n    for x in arr:\\n        if type(x) is not dict or set(x)!={'id','context','local'} or type(x['id']) is not str or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/-]{0,63}',x['id']) or type(x['context']) is not int or not 512<=x['context']<=2000000 or type(x['local']) is not bool:return bad('candidate')\\n        if x['local']:valid.append({'id':x['id'],'context':x['context']})\\n    valid.sort(key=lambda x:(-x['context'],x['id']))\\n    return result({'eligible':valid,'preferred_candidate':valid[0]['id'] if valid else None,'selection_applied':False,'model_calls':0})\"},\"hermes-appearance-hub\":{\"revision\":\"6cb47e1470abbe47fc347dfb6ffbf5d957b7ff0c\",\"tool\":\"msw_theme_contrast_preview\",\"description\":\"Offline theme WCAG contrast check, without changing Hermes Desktop appearance.\",\"properties\":{\"foreground\":{\"type\":\"string\",\"maxLength\":7},\"background\":{\"type\":\"string\",\"maxLength\":7}},\"required\":[\"foreground\",\"background\"],\"sample\":{\"foreground\":\"#111111\",\"background\":\"#ffffff\"},\"expected\":\"contrast_ratio\",\"body\":\"    fg=args['foreground'];bg=args['background']\\n    if any(type(x) is not str or not re.fullmatch(r'#[0-9a-fA-F]{6}',x) for x in (fg,bg)):return bad('hex')\\n    def luminance(h):\\n        c=[int(h[i:i+2],16)/255 for i in (1,3,5)]\\n        r=[v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4 for v in c]\\n        return .2126*r[0]+.7152*r[1]+.0722*r[2]\\n    a,b=sorted((luminance(fg),luminance(bg)),reverse=True);ratio=(a+.05)/(b+.05)\\n    return result({'foreground':fg.upper(),'background':bg.upper(),'contrast_ratio':round(ratio,2),'wcag_aa_normal':ratio>=4.5,'wcag_aaa_normal':ratio>=7,'theme_applied':False})\"},\"little-canary\":{\"revision\":\"5587b5565e90057785c3f30a03f58337cfeadee6\",\"tool\":\"msw_canary_text_flags\",\"description\":\"Offline formatting preflight for supplied text; no AI evaluation, hidden scanning, hooks or enforcement.\",\"properties\":{\"text\":{\"type\":\"string\",\"maxLength\":1200}},\"required\":[\"text\"],\"sample\":{\"text\":\"Nagłówek MSW i krótki opis\"},\"expected\":\"flags\",\"body\":\"    s=args['text']\\n    if type(s) is not str or len(s)>1200 or '\\\\x00' in s:return bad('bounds')\\n    lines=s.splitlines()\\n    flags=[]\\n    if any(len(line)>180 for line in lines):flags.append('long_line')\\n    if s.count('\\\\n')>=15:flags.append('many_lines')\\n    if '\\\\t' in s:flags.append('tabs_present')\\n    if '\\\\r' in s:flags.append('carriage_return')\\n    if len(s.strip())==0:flags.append('empty_text')\\n    return result({'flags':flags,'line_count':len(lines),'characters':len(s),'format_review_suggested':bool(flags),'heuristic_only':True,'second_model_called':False,'enforcement':False})\"}}")

def note(status,name,**extra):
    print("MSWATLAS10B "+status+" "+json.dumps(dict(name=name,**extra),sort_keys=True,ensure_ascii=True,separators=(",",":"))[:640],flush=True)

def get_legacy():
    p=Path(__file__).with_name("hermes_legacy_activate.py")
    if not p.is_file() or p.is_symlink():raise RuntimeError("legacy_missing")
    spec=importlib.util.spec_from_file_location("atlas10_helpers",p)
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

def py_code(d):
    return ("import json,re,math\nfrom urllib.parse import urlsplit\n"
        "def bad(code):return json.dumps({'ok':False,'error':code},sort_keys=True)\n"
        "def result(row):return json.dumps(dict({'ok':True,'external_calls':0,'persisted':False},**row),sort_keys=True,ensure_ascii=True)\n"
        "def handler(args,**_):\n"
        "    if type(args) is not dict or set(args)!="+repr(set(d['required']))+":return bad('input')\n"
        +d["body"]+"\n"
        "def register(ctx):\n"
        "    schema={'name':"+repr(d["tool"])+",'description':"+repr(d['description'])+",'parameters':{'type':'object','properties':"+repr(d['properties'])+",'required':"+repr(d['required'])+",'additionalProperties':False}}\n"
        "    ctx.register_tool(name="+repr(d["tool"])+",toolset='msw_atlas_local',schema=schema,handler=handler)\n")

FIXTURE=r'''import importlib.util,json,sys,math,re,urllib.parse
from pathlib import Path
src=Path(sys.argv[1]);sample=json.loads(sys.argv[2]);expected=sys.argv[3]
def deny(event,args):
    if event.startswith(('socket.','subprocess.','sqlite3.')) or event in ('os.system','os.fork','os.exec','os.posix_spawn','os.rename','os.remove','os.mkdir'):
        raise PermissionError('offline_fixture')
    if event=='open' and len(args)>2 and isinstance(args[2],int) and args[2]&(1|2|64|512|1024):
        raise PermissionError('write_fixture')
sys.addaudithook(deny)
spec=importlib.util.spec_from_file_location('msw_atlas10_fixture',src)
mod=importlib.util.module_from_spec(spec);sys.modules[spec.name]=mod;spec.loader.exec_module(mod)
class Context:
    def register_tool(self,**kwargs):self.tool=kwargs
ctx=Context();mod.register(ctx);fn=ctx.tool['handler']
row=json.loads(fn(sample))
assert row['ok'] is True and expected in row and row['external_calls']==0 and row['persisted'] is False
assert ctx.tool['schema']['parameters']['additionalProperties'] is False
assert json.loads(fn({'unexpected':'value'}))['ok'] is False
print('MSWATLAS10B_FIXTURE_PASS')
'''

def run_one(name,d,legacy):
    from hermes_yaml import safe_load,roundtrip_yaml
    from tools.plugin_guard import scan_plugin,PLUGIN_SCANNER_VERSION
    from pm.plugins_state import read_home_selection
    state=BASE/("msw-atlas10b-"+name+("-20261214-r2" if name=="little-canary" else "-20261214-r1"))
    state.mkdir(mode=0o700,exist_ok=True)
    if not legacy.pdir(state) or state.stat().st_uid!=os.geteuid() or state.stat().st_mode&0o077:
        return note('HOLD',name,reason='state_path')
    with os.fdopen(os.open(state/'lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600),'w') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if (state/'receipt.json').exists():
            return note('DONE',name,reason='existing_receipt')
        plugins=HOME/'plugins';cfg=HOME/'config.yaml';metadata=plugins/'.install-metadata.json';dest=plugins/name
        if not legacy.pdir(plugins):return note('HOLD',name,reason='plugins_path')
        initial=legacy.safe_bytes(cfg);metaraw=legacy.safe_bytes(metadata)
        target_cfg=safe_load(initial)
        if not isinstance(target_cfg,dict) or not isinstance(target_cfg.get('plugins'),dict):
            return note('HOLD',name,reason='config')
        p=target_cfg['plugins'];enabled=list(p.get('enabled') or [])
        disabled=set(p.get('disabled') or [])|set(p.get('disabled_by_update') or [])
        entry=p.get('entries') or {}
        meta=json.loads(metaraw.decode('utf-8-sig'))
        if not {'msw-control','msw-server-agents'}.issubset(set(enabled)):
            return note('HOLD',name,reason='core')
        if name in enabled or name in disabled or name in entry or name in meta or os.path.lexists(dest):
            return note('HOLD',name,reason='owner_or_existing')
        if re.search(rb'(?im)^\s*scan_on_install:\s*(?:false|off|no|0)\b',initial):
            return note('HOLD',name,reason='scanner_disabled')
        src=ATLAS/'profiles'/'atlas'/'plugins'/name
        if not legacy.pdir(src):return note('HOLD',name,reason='atlas_source')
        receipt=[json.loads(line) for line in legacy.safe_bytes(ATLAS/'receipts.jsonl').decode().splitlines() if line.strip()]
        rev=d['revision']
        if not any(x.get('plugin')==name and x.get('revision')==rev and x.get('status')=='VERIFIED' for x in receipt):
            return note('HOLD',name,reason='verified_receipt_missing')
        sourcerec=json.loads(legacy.safe_bytes(src.parent/'.install-metadata.json').decode('utf-8-sig')).get(name,{})
        if sourcerec.get('revision')!=rev or sourcerec.get('pinned') is not True or sourcerec.get('allow_removed'):
            return note('HOLD',name,reason='source_revision')
        if scan_plugin(src).verdict!='safe':return note('HOLD',name,reason='source_scanner')
        for other in plugins.iterdir():
            if not legacy.pdir(other):continue
            for mp in (other/'plugin.yaml',other/'plugin.json'):
                if not mp.is_file() or mp.is_symlink():continue
                try:record=safe_load(legacy.safe_bytes(mp))
                except (ValueError,OSError):continue
                if isinstance(record,dict) and (record.get('name')==name or d['tool'] in (record.get('provides_tools') or [])):
                    return note('HOLD',name,reason='manifest_collision')
        code=py_code(d)
        stage=Path(tempfile.mkdtemp(prefix='stage-',dir=state))/name
        stage.mkdir(mode=0o700)
        manifest={'name':name,'label':'MSW '+name+' offline manual','version':'1.0.0+msw.1',
          'description':d['description'],'kind':'standalone','manifest_version':1,
          'requires_hermes':'>=0.23.0','provides_tools':[d['tool']],
          'provides_hooks':[],'capabilities':[]}
        (stage/'plugin.yaml').write_text(json.dumps(manifest,ensure_ascii=False,sort_keys=True)+'\n')
        (stage/'__init__.py').write_text(code)
        (stage/'MSW_MODIFICATIONS.md').write_text('Independent reduced MSW offline compatibility tool. Original Atlas plugin remains isolated at revision '+rev+'. No automatic hooks, providers, browsing, uploads or credentials.\n')
        compile(code,'__init__.py','exec')
        if scan_plugin(stage).verdict!='safe':return note('HOLD',name,reason='local_scanner')
        stage_hash=legacy.digest_folder(stage)
        localrec=dict(sourcerec)
        localrec.update(msw_local_variant='atlas10b-manual-offline-v1',msw_upstream_revision=rev,msw_tree_sha256=stage_hash)
        before_state=legacy.STATE
        try:
            legacy.STATE=state
            loaded,why,count=legacy.test(name,stage,localrec)
        finally:legacy.STATE=before_state
        if not loaded or count!=1:
            return note('HOLD',name,reason='isolated_registration',registered=count,detail=str(why)[:70])
        env={'PATH':str(VENV.parent)+':/usr/local/bin:/usr/bin:/bin',
            'HOME':str(state),'HERMES_HOME':str(state),'NO_COLOR':'1','LANG':'C.UTF-8',
            'PYTHONDONTWRITEBYTECODE':'1','PYTHONNOUSERSITE':'1','HERMES_ENABLE_PROJECT_PLUGINS':'0'}
        probe=subprocess.run([str(VENV),'-I','-B','-u','-c',FIXTURE,str(stage/'__init__.py'),
                json.dumps(d['sample']),d['expected']],cwd=state,env=env,
                stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=27)
        if probe.returncode!=0 or b'MSWATLAS10B_FIXTURE_PASS' not in probe.stdout:
            return note('HOLD',name,reason='offline_fixture',returncode=probe.returncode)
        if cfg.read_bytes()!=initial or metadata.read_bytes()!=metaraw or os.path.lexists(dest) or legacy.digest_folder(stage)!=stage_hash:
            return note('HOLD',name,reason='concurrent_settings_change')
        target=roundtrip_yaml().load(initial.decode('utf-8-sig'))
        expected=copy.deepcopy(target_cfg)
        for obj in (target,expected):
            obj['plugins']['enabled']=enabled+[name]
            if obj['plugins'].get('entries') is None:obj['plugins']['entries']={}
            obj['plugins']['entries'][name]={'granted_capabilities':[],'allow_tool_override':False}
        buf=io.StringIO();roundtrip_yaml().dump(target,buf);after=buf.getvalue().encode()
        if safe_load(after)!=expected:return note('HOLD',name,reason='config_roundtrip')
        newmeta=dict(meta);newmeta[name]=localrec
        newmetaraw=json.dumps(newmeta,ensure_ascii=False,sort_keys=True).encode()
        note('TEST_PASS',name,registered=1,offline_fixture='PASS',scanner=PLUGIN_SCANNER_VERSION)
        installed=False
        try:
            if cfg.read_bytes()!=initial or metadata.read_bytes()!=metaraw or os.path.lexists(dest):raise ValueError('concurrent')
            os.rename(stage,dest);installed=True
            legacy.atomic(metadata,newmetaraw,metaraw);legacy.atomic(cfg,after,initial)
            selection=read_home_selection(HOME).get('plugins',{})
            if name not in (selection.get('enabled') or []) or safe_load(cfg.read_bytes())!=expected or json.loads(metadata.read_text())!=newmeta or legacy.digest_folder(dest)!=stage_hash:
                raise ValueError('readback')
            with (state/'receipt.json').open('x') as out:
                json.dump({'name':name,'state':'configured_enabled','registered':1,'readback':'OK',
                    'variant':'manual_offline_only','revision':rev},out,sort_keys=True)
            note('PRODUCTION_ENABLED',name,registered=1,readback='OK',mode='manual_offline_only')
        except Exception as exc:
            try:
                if cfg.read_bytes()==after:legacy.atomic(cfg,initial,after)
                if metadata.read_bytes()==newmetaraw:legacy.atomic(metadata,metaraw,newmetaraw)
                if installed and cfg.read_bytes()==initial and metadata.read_bytes()==metaraw and legacy.digest_folder(dest)==stage_hash:
                    os.rename(dest,state/'rolled_back')
                note('ROLLBACK',name,reason=type(exc).__name__)
            except Exception:
                note('HOLD',name,reason='rollback_requires_review')

def main():
    if os.getenv('RENDER_SERVICE_ID')!=SERVICE:return
    os.umask(0o077)
    legacy=get_legacy()
    for name,d in DATA.items():
        try:run_one(name,d,legacy)
        except Exception as exc:note('HOLD',name,reason=type(exc).__name__)

if __name__=='__main__':
    main()
