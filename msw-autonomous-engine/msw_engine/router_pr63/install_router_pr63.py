#!/usr/bin/env python3
"""Add a reviewed metadata-only native skill. No config edits or skill execution.
Only the existing, authorized registry reader can supply the private snapshot.
The pinned previous router is not overwritten. Fail closed on any mismatch.
"""
from __future__ import annotations
import fcntl
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SERVICE = 'srv-dbltdb9srm7s73ec0v00'
BASE = Path('/var/data/msw-hermes')
HOME = BASE / 'home'
ROOT = HOME / 'skills'
PY = BASE / 'envs/v0.23.0-2bd378ed1b8d/bin/python'
STATE = BASE / 'msw-native-skills-router-pl-pr63-20261215'
NAME = 'msw-skills-router-pl-pr63'
VERSION = '36b03cf1fa0602d44519464ca7f32503f78edf0b6386195ccf2bab01dd4a0527'
CATALOG_PIN = '080d1c857c8704de5605a014efd5c57a5401e16872e469fcdd1322716c4ca0e6'
TSV_PIN = '9b5e299d88868e88ea66d9bf279e85aef1db3608a10dd5f65f824681f29e37ea'
ROUTER_COMMIT = '0569da051cbd4f1496b6ef66cc3246b49dc174d7'
PINS = {'skill-match-pr63.mjs':'74025a982518cd317af3e5768c75cedc101ecef6c548c6fcdd2b8d359b6590e1',
        'route-pr63.mjs':'e23ef3abb0ad5798be64e25a2d6458c5fd866b5908ba257d5ab964026a447f8a',
        'SKILL.md':'00ce9ab9b7b26f01e50ed7205da1c27dd4cb5c42361206b71f30cacb78c9fcae'}
ROW_FIELDS=('name','title','repo','license','documents','url')


def require(ok, code):
    if not ok: raise ValueError(code)


def sha(raw): return hashlib.sha256(raw).hexdigest()


def realdir(p):
    return p.is_dir() and p.resolve()==p and p.stat().st_uid==os.geteuid()


def safe_read(p, maxsize=1000000, private=False):
    require(p.resolve()==p,'PATH')
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,'rb') as f:
        s=os.fstat(f.fileno())
        require(stat.S_ISREG(s.st_mode) and s.st_uid in (0,os.geteuid()) and s.st_nlink==1 and s.st_size<=maxsize,'FILE')
        if private: require(s.st_uid==os.geteuid() and s.st_mode&0o077==0,'PRIVATE_MODE')
        raw=f.read(maxsize+1)
    require(len(raw)<=maxsize,'SIZE')
    return raw


def exclusive_write(p, raw):
    fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb') as f:
        f.write(raw); f.flush(); os.fsync(f.fileno())
    require(safe_read(p,private=True)==raw,'READBACK')


def shape(row):
    require(isinstance(row,dict) and set(ROW_FIELDS)<=set(row),'ROW')
    r={k:row[k] for k in ROW_FIELDS}
    require(isinstance(r['name'],str) and re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,127}',r['name']) is not None,'NAME')
    require(isinstance(r['title'],str) and 0<len(r['title'])<=160 and not any(c in r['title'] for c in '\r\n\t'),'TITLE')
    require(isinstance(r['repo'],str) and re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',r['repo']) is not None,'REPO')
    require(isinstance(r['license'],str) and len(r['license'])<=100,'LICENSE')
    require(type(r['documents']) is int and 1<=r['documents']<=10000,'DOCUMENTS')
    require(isinstance(r['url'],str) and len(r['url'])<=1500 and re.fullmatch(r'https://github\.com/'+re.escape(r['repo'])+r'/blob/[a-fA-F0-9]{40}/[^?#\r\n]+',r['url']) is not None,'URL')
    return r


def snapshot(rows):
    require(isinstance(rows,list) and len(rows)==746,'COUNT')
    rows=[shape(r) for r in rows]
    require(len({r['name'] for r in rows})==746,'DUPLICATE')
    tsv=('\n'.join(r['name']+'\t'+r['title'] for r in rows)+'\n').encode()
    require(sha(tsv)==TSV_PIN,'TSV_PIN')
    raw=(json.dumps(rows,ensure_ascii=False,sort_keys=True,separators=(',',':'))+'\n').encode()
    require(sha(raw)==CATALOG_PIN,'CATALOG_PIN')
    return raw


def identity(client):
    r=client.call('status')
    require(isinstance(r,dict) and r.get('status')=='CONNECTED' and r.get('paused') is False and r.get('agentId')=='hermes-render-central','REGISTRY_IDENTITY')


def registry_client():
    client_dir=BASE/'msw-ai-registry'
    require(realdir(client_dir),'REGISTRY_DIR')
    src=client_dir/'hermes_panel_client.py'
    require(src.is_file() and src.resolve()==src and src.stat().st_uid==os.geteuid(),'REGISTRY_CLIENT')
    if str(client_dir) not in sys.path:
        sys.path.append(str(client_dir))
    from hermes_panel_client import Client
    return Client()


def collect(client):
    identity(client); rows=[]; deadline=time.monotonic()+240
    for p in range(1,64):
        require(time.monotonic()<deadline,'DEADLINE')
        r=client.call('msw.skills',dict(skill='github',action='run',topic='LIST '+str(p)))
        require(isinstance(r,dict) and r.get('ok') is True and r.get('page')==p and r.get('pages')==63 and r.get('total')==746 and r.get('summary',{}).get('version')==VERSION and r.get('summary',{}).get('mode')=='reviewed_text_only','PAGE')
        part=r.get('rows');require(isinstance(part,list) and len(part)==(12 if p<63 else 2),'PAGE_COUNT')
        rows.extend(shape(x) for x in part)
    identity(client);return snapshot(rows)


def node_binary():
    exe=shutil.which('node');require(exe is not None,'NODE_UNAVAILABLE')
    p=Path(exe).resolve();s=p.stat()
    require(stat.S_ISREG(s.st_mode) and s.st_uid in (0,os.geteuid()) and s.st_mode&0o022==0,'NODE_UNTRUSTED')
    r=subprocess.run([str(p),'--version'],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=10,env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8'})
    v=re.fullmatch(rb'v(\d+)\.\d+\.\d+\s*',r.stdout)
    require(r.returncode==0 and v is not None and int(v.group(1))>=18,'NODE_VERSION')
    return p


def local_check(node,p):
    r=subprocess.run([str(node),str(p/'route-pr63.mjs'),'--check'],cwd=p,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=90,env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','HOME':str(p)})
    data=json.loads(r.stdout)
    require(r.returncode==0 and data=={'ok':True,'version':VERSION,'count':746,'explicitRoundTrips':746,'semanticPassed':5,'semanticTotal':5,'actionsExecuted':False,'externalCalls':0,'costUsd':0},'SELFTEST')
    return data


def visible(home,include_disabled=False):
    code='''from tools.skills_tool import _skill_catalog\nimport json,sys\nrows=_skill_catalog(skip_disabled=sys.argv[1]=='0',include_hidden=True)\nprint('MSW_ROUTER_PR63_CATALOG '+json.dumps([[x['name'],x['load_name'],str(x['path'])] for x in rows if x['name'].lower()=='msw-skills-router-pl-pr63']))'''
    env=dict(PATH=str(PY.parent)+':/usr/local/bin:/usr/bin:/bin',HOME=str(home),HERMES_HOME=str(home),LANG='C.UTF-8',HERMES_ENABLE_PROJECT_PLUGINS='0',NO_COLOR='1',PYTHONDONTWRITEBYTECODE='1',TERMINAL_CWD=str(STATE))
    r=subprocess.run([str(PY),'-I','-B','-c',code,str(int(include_disabled))],cwd=STATE,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=60)
    require(r.returncode==0 and b'MSW_ROUTER_PR63_CATALOG ' in r.stdout,'NATIVE_CATALOG')
    return json.loads(r.stdout.split(b'MSW_ROUTER_PR63_CATALOG ')[-1].splitlines()[0])


def verify_visible(home):
    target=home/'skills'/NAME/'SKILL.md'
    require(visible(home)==[[NAME,NAME,str(target)]] and target.resolve()==target,'NATIVE_VISIBILITY')


def source_files():
    p=Path(__file__).resolve().parent
    files={n:safe_read(p/n) for n in PINS}
    require(all(sha(files[n])==h for n,h in PINS.items()),'SOURCE_PIN')
    return files


def verify_release(dest,files):
    require(realdir(dest),'DEST_DIR')
    for n,raw in files.items():require(safe_read(dest/n,private=True)==raw,'EXISTING_CONFLICT')
    require(sha(safe_read(dest/'catalog.json',private=True))==CATALOG_PIN,'CATALOG_PIN')


def run():
    require(os.getenv('RENDER_SERVICE_ID')==SERVICE,'SERVICE')
    os.umask(0o077)
    require(all(realdir(p) for p in (BASE,HOME,ROOT,PY.parent)),'BASE_DIR')
    node=node_binary();files=source_files();cfg=HOME/'config.yaml'
    old=safe_read(cfg);old_tsv=safe_read(ROOT/'msw-skills-router-offline-pl'/'catalog.tsv',private=True)
    require(sha(old_tsv)==TSV_PIN,'V3_SNAPSHOT')
    STATE.mkdir(mode=0o700,exist_ok=True);require(realdir(STATE),'STATE_DIR')
    with os.fdopen(os.open(STATE/'lock',os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW,0o600),'w') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        client=registry_client()
        # Apply the pause gate to both a new installation and an idempotent
        # restart of an already installed release.
        identity(client)
        dest=ROOT/NAME;receipt=STATE/'receipt.json'
        if os.path.lexists(dest):
            verify_release(dest,files);verify_visible(HOME);proof=local_check(node,dest)
            require(safe_read(cfg)==old,'CONFIG_CHANGED')
            if os.path.lexists(receipt):require(json.loads(safe_read(receipt,private=True)).get('routerCommit')==ROUTER_COMMIT,'RECEIPT')
            else: exclusive_write(receipt,(json.dumps(dict(proof,routerCommit=ROUTER_COMMIT,nativeVisible=True,previousV3Preserved=True,configUnchanged=True),sort_keys=True)+'\n').encode())
            print('MSW_PR63_NATIVE VERIFIED '+json.dumps(dict(proof,routerCommit=ROUTER_COMMIT,nativeVisible=True,previousV3Preserved=True,created=False),sort_keys=True),flush=True);return
        require(not os.path.lexists(receipt) and not visible(HOME,True),'NAME_COLLISION')
        raw=collect(client)
        with tempfile.TemporaryDirectory(dir=STATE) as tmp:
            trial=Path(tmp);(trial/'skills').mkdir(mode=0o700);stage=trial/'skills'/NAME;stage.mkdir(mode=0o700)
            for n,data in files.items():exclusive_write(stage/n,data)
            exclusive_write(stage/'catalog.json',raw);verify_release(stage,files)
            proof=local_check(node,stage);verify_visible(trial)
            require(safe_read(cfg)==old and not os.path.lexists(dest) and not visible(HOME,True),'CONFIG_OR_NAME_CHANGED')
            require(stage.stat().st_dev==ROOT.stat().st_dev,'FILESYSTEM')
            # Atomically publish the validated directory on the same filesystem; no V3 overwrite.
            stage.rename(dest)
            try:
                verify_release(dest,files);verify_visible(HOME);require(safe_read(cfg)==old,'CONFIG_CHANGED')
            except Exception:
                # Move only our newly published release back into the temporary staging area.
                dest.rename(trial/'quarantine');raise
        result=dict(proof,routerCommit=ROUTER_COMMIT,nativeVisible=True,previousV3Preserved=True,configUnchanged=True,created=True)
        exclusive_write(receipt,(json.dumps(result,sort_keys=True)+'\n').encode())
        print('MSW_PR63_NATIVE VERIFIED '+json.dumps(result,sort_keys=True),flush=True)


if __name__=='__main__':
    try: run()
    except Exception as exc:
        # Never log registry responses, credentials or customer content.
        code=str(exc); print('MSW_PR63_NATIVE HOLD '+(code if type(exc) is ValueError and re.fullmatch(r'[A-Z_]{1,48}',code) else type(exc).__name__),flush=True);sys.exit(1)

