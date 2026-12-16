"""Install verified packages in a disabled, isolated 0.23.4 profile only.
No plugin import, API, credentials, pip, production profile or launcher changes.
"""
from pathlib import Path
import fcntl, hashlib, json, os, shutil, tempfile
from importlib.metadata import version,PackageNotFoundError
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
DEPS={"agentiker-code-intel":["tree-sitter==0.26.1","ast-grep-py==0.51.1","tree-sitter-python==0.25.0","tree-sitter-typescript==0.23.2","tree-sitter-javascript==0.25.0","tree-sitter-go==0.25.0","tree-sitter-rust==0.24.2","tree-sitter-java==0.23.5","rich>=13.0,<15","PyYAML>=6.0,<7"],"agentiker-scout":["PyYAML>=6.0,<7","packaging>=23.0,<27"],"atlara-provider":[]}

BASE=Path('/var/data/msw-hermes')
SRC=BASE/'atlas-version-preflight-20261214-r1'
OUT=BASE/'msw-atlas-offline-0234-v1'
PY=BASE/'upgrade-0.23.4-8fc037444731-r1/env'
NAMES=('agentiker-code-intel','agentiker-scout','atlara-provider')
PIN='af3684be48f1455d80fc75b063acfa2cb7e9bc7b'

def need(ok):
    if not ok: raise ValueError('verification')

def blob(b):
    return hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()

def read(p,limit=5000000):
    need(p.resolve()==p and p.is_file() and p.stat().st_nlink==1 and p.stat().st_size<=limit)
    return p.read_bytes()

def check(root,spec):
    need(root.resolve()==root and root.is_dir())
    files={f[0] for f in spec['files']}
    paths=list(root.rglob('*'))
    need(not any(p.is_symlink() for p in paths))
    need({p.relative_to(root).as_posix() for p in paths if not p.is_dir()}==files)
    for name,h,n in spec['files']:
        p=root/name
        need(p.is_relative_to(root) and '..' not in p.parts)
        data=read(p)
        need(len(data)==n and blob(data)==h)
    need('plugin.yaml' in files and '0.23.4' in SpecifierSet(spec['requires_hermes']))
    missing=[]
    for dep in DEPS[spec['name']]:
        req=Requirement(dep)
        if req.marker and not req.marker.evaluate(): continue
        try: ok=version(req.name) in req.specifier
        except PackageNotFoundError: ok=False
        if not ok: missing.append(req.name)
    return dict(name=spec['name'],files=len(files),missing=missing,
                auth_required=spec['name']=='atlara-provider',enabled=False)

def build(home,specs):
    plugins=home/'plugins'
    plugins.mkdir(mode=0o700)
    cfg={'plugins':{'enabled':[],'disabled':list(NAMES),'auto_update_check_hours':0}}
    (home/'config.yaml').write_text(json.dumps(cfg))
    for spec in specs:
        name=spec['name']
        need(name in NAMES)
        origin=SRC/name
        report=json.loads(read(origin/'review.json'))
        need(report['revision']==spec['revision'] and report['name']==name and
             report['verdict']=='safe' and report['source_verified'] is True and
             report['target_version_allowed'] is True and not report['syntax_failures']
             and not report['unknown_target_hooks'] and report['code_executed'] is False)
        check(origin/'source',spec)
        for rel,h,n in spec['files']:
            data=read(origin/'source'/rel)
            need(blob(data)==h and len(data)==n)
            target=plugins/name/rel
            target.parent.mkdir(parents=True,exist_ok=True)
            with target.open('xb') as f: f.write(data)
            target.chmod(0o600)

def audit(home,specs):
    need(home.resolve()==home and home.is_dir() and home.stat().st_mode&0o077==0)
    need(json.loads(read(home/'config.yaml'))=={'plugins':{'enabled':[],'disabled':list(NAMES),'auto_update_check_hours':0}})
    need({p.name for p in (home/'plugins').iterdir()}==set(NAMES))
    return [check(home/'plugins'/s['name'],s) for s in specs]

def main():
    import sys
    need(Path(sys.prefix)==PY and BASE.resolve()==BASE)
    os.umask(0o077)
    raw=read(Path(__file__).with_name('msw_atlas_version_preflight_pins.json'),100000)
    need(blob(raw)==PIN)
    doc=json.loads(raw)
    specs=[s for s in doc['candidates'] if s['name'] in NAMES]
    need(len(specs)==3 and {s['name'] for s in specs}==set(NAMES))
    with os.fdopen(os.open(BASE/'msw-atlas-offline-0234.lock',os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW,0o600),'w') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if not os.path.lexists(OUT):
            need(shutil.disk_usage(BASE).free>1100000000)
            with tempfile.TemporaryDirectory(dir=BASE,prefix='atlas-profile-') as tmp:
                home=Path(tmp)/'profile'
                home.mkdir(mode=0o700)
                build(home,specs)
                audit(home,specs)
                os.rename(home,OUT)
        rows=audit(OUT,specs)
        print('MSWATLASOFFLINE VERIFIED',json.dumps(dict(profile='isolated-0.23.4',packages=rows,production_enabled=0)),flush=True)


# Install exact binary distributions into the offline profile, not the live
# interpreter. Verify wheel RECORDs and names without importing plugin code.
def prepare_libraries():
    import base64,csv,subprocess
    from importlib.metadata import distributions
    from packaging.utils import canonicalize_name
    state=PY.parent
    paths=[state/'pinned-tools/uv',BASE/'envs/v0.23.0-2bd378ed1b8d/bin/uv',BASE/'home/tools/uv/bin/uv',BASE/'home/tools/uv',BASE/'bin/uv',Path('/usr/local/bin/uv')]
    env=dict(PATH='/usr/local/bin:/usr/bin:/bin',HOME=str(OUT),UV_NO_CONFIG='1',UV_NO_PROGRESS='1',UV_PYTHON_DOWNLOADS='never',UV_HTTP_RETRIES='1',UV_HTTP_TIMEOUT='15',LANG='C.UTF-8')
    uv=None
    for p in paths:
        if p.is_file() and os.access(p,os.X_OK) and (p.resolve().is_relative_to(BASE) or p.resolve().is_relative_to(Path('/usr'))):
            if subprocess.run([str(p),'--version'],env=env,capture_output=True,timeout=5).stdout.startswith(b'uv 0.13.5'):
                uv=str(p);break
    targets={'PyYAML':'6.0.3'}
    targets.update(dict(d.split('==') for d in DEPS['agentiker-code-intel'] if '==' in d))
    def confirm(dest,name,ver):
        need(dest.resolve()==dest and dest.is_dir())
        ds=list(distributions(path=[str(dest)]))
        need(len(ds)==1 and canonicalize_name(ds[0].name)==canonicalize_name(name) and ds[0].version==ver)
        rows=ds[0].read_text('RECORD')
        need(rows)
        count=0
        for rel,h,n in csv.reader(rows.splitlines()):
            path=dest/rel
            need(path.resolve().is_relative_to(dest) and path.is_file() and not path.is_symlink())
            if not h:
                need(path.name=='RECORD' or path.suffix=='.pyc')
                continue
            need(h.startswith('sha256=') and path.stat().st_size==int(n))
            need(base64.urlsafe_b64encode(hashlib.sha256(path.read_bytes()).digest()).decode().rstrip('=')==h[7:])
            count+=1
        need(count>0)
    root=OUT/'libraries'
    root.mkdir(exist_ok=True,mode=0o700)
    need(root.resolve()==root)
    done=[];held={}
    receipt=root/'install-v2.json'
    prior=json.loads(read(receipt)) if receipt.is_file() else {}
    for name,ver in targets.items():
        dest=root/(name+'-'+ver)
        try:
            if not os.path.lexists(dest):
                if prior:held[name]='held_previous';continue
                if not uv:held[name]='uv_not_available';continue
                if shutil.disk_usage(BASE).free<1200000000:held[name]='reserve';continue
                with tempfile.TemporaryDirectory(dir=root,prefix='.install-') as tmp:
                    trial=Path(tmp)/'lib'
                    cmd=[uv,'pip','install','--python',str(PY/'bin/python'),'--target',str(trial),'--no-cache','--no-deps','--only-binary',':all:','--default-index','https://pypi.org/simple',name+'=='+ver]
                    r=subprocess.run(cmd,cwd=tmp,env=env,stdin=subprocess.DEVNULL,capture_output=True,timeout=26)
                    if r.returncode:
                        held[name]=next((reason for reason in ('no solution','wheel','unexpected argument','cannot be used','certificate','failed to download','network','permission denied') if reason in r.stderr.decode('utf8','ignore').lower()),'resolver')
                        continue
                    confirm(trial,name,ver)
                    if not os.path.lexists(dest):os.rename(trial,dest)
            confirm(dest,name,ver)
            done.append(name)
        except Exception as exc:held[name]=type(exc).__name__
    if not prior:
        with receipt.open('x') as out:json.dump(dict(verified=done,held=held),out)
    print('MSWATLASOFFLINE LIBRARIES',json.dumps(dict(verified=done,held=held,live_changes=False)),flush=True)

if __name__=='__main__':
    main()
    prepare_libraries()
