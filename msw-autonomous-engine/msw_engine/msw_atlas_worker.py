"""Local production release inspection, via a separate Hermes 0.23.4 worker.
Only two pinned, scan-approved plugins. No messaging, providers or shared user state.
"""
import ast, hashlib, json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path
BASE=Path('/var/data/msw-hermes')
RUNTIME=BASE/'upgrade-0.23.4-8fc037444731-r1'
OFF=BASE/'msw-atlas-offline-0234-v1'
ROOT=BASE/'msw-release-inspector-v1'
SRC=Path(__file__).resolve().parent
TASKS={'agentiker-code-intel':'code_graph','agentiker-scout':'analysis'}
CORE='fd3754a01ca18a8bbabb6cfa2c800377f063546c'
def require(ok,reason):
    if not ok: raise ValueError(reason)
def blob(b):
    return hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()
def read(p):
    require(p.is_file() and p.resolve()==p and p.stat().st_size<=5000000,'file')
    return p.read_bytes()
def pin():
    raw=read(SRC/'msw_atlas_offline.py')
    require(blob(raw)==CORE,'core')
    env={'__name__':'atlas_verified','__file__':str(SRC/'msw_atlas_offline.py')}
    exec(compile(raw,env['__file__'],'exec'),env)
    manifest=read(SRC/'msw_atlas_version_preflight_pins.json')
    require(blob(manifest)==env['PIN'],'manifest')
    return env,json.loads(manifest)
def inspect_result(name,out,edges,count):
    require(isinstance(out,str) and len(out)<500000,'output')
    if name=='agentiker-code-intel':
        def unique_object(pairs):
            data={}
            for key,value in pairs:
                require(key not in data,'metrics')
                data[key]=value
            return data
        try:data=json.loads(out,object_pairs_hook=unique_object)
        except (json.JSONDecodeError,TypeError,ValueError):raise ValueError('metrics')
        require(isinstance(data,dict) and set(data)=={'total_files'} and type(data.get('total_files')) is int and data['total_files']==count,'metrics')
        return dict(files=count)
    lines=[line.strip() for line in out.splitlines() if line.strip()]
    expected={'flowchart LR',*(a+' --> '+b for a,b in edges)}
    require(edges and len(lines)==len(expected) and set(lines)==expected,'graph')
    return dict(edges=len(edges))
def extract_result(lines,name):
    records=[line for line in lines if line.startswith('MSW_RESULT ')]
    require(len(records)==1,'proof')
    try:row=json.loads(records[0][11:])
    except (json.JSONDecodeError,TypeError,ValueError):raise ValueError('proof')
    require(isinstance(row,dict) and row.get('name')==name and row.get('enabled') is True,'proof')
    return row
def run(name,libs):
    work=Path.cwd()
    area=work/'release'
    sys.path[:0]=[str(RUNTIME/'release')]+libs
    def guard(event,args):
        if event.startswith(('socket.','subprocess.','os.exec','os.spawn','os.posix_spawn','os.fork','os.system','os.kill','os.link','os.symlink')):
            if event not in ('socket.__new__','socket.gethostname'): raise PermissionError('offline')
        if event=='open' and isinstance(args[0],(bytes,str)):
            path=Path(os.fsdecode(args[0])).resolve()
            if path==Path('/dev/null'):return
            writable=(args[2] or 0)&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND)
            if writable and not path.is_relative_to(work): raise PermissionError('readonly')
            if not any(path.is_relative_to(d) for d in (work,RUNTIME,OFF/'libraries',Path(sys.base_prefix).resolve(),Path('/usr/lib'),Path('/usr/share'))) and path not in (Path('/etc/localtime'),Path('/etc/os-release'),Path('/etc/ssl/certs/ca-certificates.crt')):
                raise PermissionError('private')
        if event in ('os.remove','os.rmdir','os.rename','os.mkdir','os.chmod','os.truncate'):
            for path in args[:2 if event=='os.rename' else 1]:
                if isinstance(path,(bytes,str)) and not Path(os.fsdecode(path)).resolve().is_relative_to(work):raise PermissionError('readonly')
    # Resolve Hermes' own Git provenance before the sandbox blocks all children.
    require(blob(read(RUNTIME/'release/hermes_cli/version_info.py'))=='d2f437147253be5daa3b35a9949ceb603abbcba9','metadata')
    from hermes_cli.version_info import get_version_info
    info=get_version_info()
    require(info.base_version=='0.23.4' and info.commit=='8fc0374447313e276f6b9a2764bfc750190c966a','provenance')
    sys.addaudithook(guard)
    from hermes_cli.plugins import PluginManager
    from hermes_cli.plugins_manifest import running_hermes_version
    from tools.registry import registry
    require(str(running_hermes_version()).lstrip('v').split('+')[0]=='0.23.4','runtime')
    manager=PluginManager()
    manager.discover_and_load()
    rows=[r for r in manager.list_plugins() if r['source']=='user' and r['enabled']]
    print('MSW_REGISTRATION',len(rows),sum(int(r['tools']) for r in rows),flush=True)
    require(len(rows)==1 and rows[0]['name']==name and rows[0]['tools']>0 and not rows[0]['error'],'registration')
    tool=registry.get_entry(TASKS[name])
    require(tool is not None,'entry')
    files=list(area.glob('*.py'))
    edges=sorted({(file.stem,node.names[0].name.split('.')[0]) for file in files for node in ast.walk(ast.parse(file.read_bytes())) if isinstance(node,ast.Import) and node.names})
    args={'op':'metrics','path':str(area)} if name=='agentiker-code-intel' else {'op':'graph','type':'dependency','report':{'tool':'release','dependency_graph':{'imports':edges}}}
    output=tool.handler(args)
    if isinstance(output,str):
        print('MSW_PAYLOAD',len(output),int('total_files' in output),int('flowchart LR' in output),flush=True)
    proof=inspect_result(name,output,edges,len(files))
    print('MSW_RESULT '+json.dumps(dict(name=name,enabled=True,tools=rows[0]['tools'],hooks=rows[0]['hooks'],operation=args['op'],**proof)),flush=True)
def main():
    os.umask(0o077)
    require(Path(sys.prefix)==RUNTIME/'env' and BASE.resolve()==BASE,'prefix')
    ROOT.mkdir(mode=0o700,exist_ok=True)
    require(ROOT.resolve()==ROOT and ROOT.stat().st_mode&0o077==0,'root')
    env,doc=pin()
    for path,h,size in doc['target']['files']:
        source=read(RUNTIME/'release'/path)
        require(blob(source)==h and len(source.decode('utf8').encode('utf-16-le'))==size*2,'runtime_pin')
    receipt=json.loads(read(OFF/'libraries/install-v2.json'))
    require(not receipt['held'] and len(receipt['verified'])==9,'libraries')
    libs=[str(p) for p in (OFF/'libraries').iterdir() if p.is_dir() and p.resolve()==p and any(p.name.startswith(n+'-') for n in receipt['verified'])]
    require(len(libs)==9,'library_count')
    results=[]
    for name in TASKS:
        try:
            spec=next(s for s in doc['candidates'] if s['name']==name)
            with tempfile.TemporaryDirectory(dir=ROOT) as folder:
                work=Path(folder)
                (work/'bundled').mkdir()
                (work/'release').mkdir()
                for fn in ['msw_atlas_offline.py','msw_atlas_version_preflight.py','msw_atlas_worker.py']:
                    (work/'release'/fn).write_bytes(read(SRC/fn))
                origin=OFF/'plugins'/name
                env['check'](origin,spec)
                dest=work/'plugins'/name
                shutil.copytree(origin,dest,symlinks=True)
                env['check'](dest,spec)
                config={'plugins':{'enabled':[name],'disabled':[],'auto_update_check_hours':0}}
                (work/'config.yaml').write_text(json.dumps(config))
                runtime=dict(PATH='/usr/local/bin:/usr/bin:/bin',GIT_OPTIONAL_LOCKS='0',GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL='/dev/null',GIT_TERMINAL_PROMPT='0',HOME=folder,HERMES_HOME=folder,TMPDIR=folder,LANG='C.UTF-8',NO_COLOR='1',
                    HERMES_BUNDLED_PLUGINS=str(work/'bundled'),HERMES_ENABLE_PROJECT_PLUGINS='0',CODE_INTEL_AUTO_INSTALL='0')
                p=subprocess.run([sys.executable,'-I','-B','-u',__file__,name,*libs],cwd=work,env=runtime,
                    stdin=subprocess.DEVNULL,stderr=subprocess.STDOUT,stdout=subprocess.PIPE,timeout=60)
                lines=p.stdout.decode('utf8','replace').splitlines()
                row=None
                if not p.returncode:
                    try:row=extract_result(lines,name)
                    except ValueError:pass
                if p.returncode or row is None:
                    for line in lines:
                        if re.fullmatch(r'  File ".*/[a-zA-Z0-9_]+.py", line [0-9]+, in [a-zA-Z0-9_<>]+',line):print('MSWATLASWORKER FRAME',line.rsplit('/',1)[1],flush=True)
                        if re.fullmatch(r'MSW_(REGISTRATION|PAYLOAD) [0-9 ]+',line):print('MSWATLASWORKER',name,line,flush=True)
                    error=next((x[:110] for x in reversed(lines) if re.fullmatch(r"[a-zA-Z.]*Error: [a-zA-Z0-9_.' \-]+",x)),'no_result')
                    print('MSWATLASWORKER HOLD',name,p.returncode,error,flush=True)
                    continue
                results.append(row)
                print('MSWATLASWORKER ACTIVE',json.dumps(row),flush=True)
        except Exception as e:
            print('MSWATLASWORKER HOLD',name,type(e).__name__,flush=True)
    with tempfile.NamedTemporaryFile(mode='w',dir=ROOT,delete=False) as f:
        json.dump({'scope':'release_inspection','active':results,'main_profile_changed':False},f)
    os.replace(f.name,ROOT/'latest.json')
if __name__=='__main__':
    if len(sys.argv)==1:main()
    elif sys.argv[1] in TASKS:run(sys.argv[1],sys.argv[2:])

