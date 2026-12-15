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

if __name__=='__main__':
    main()
