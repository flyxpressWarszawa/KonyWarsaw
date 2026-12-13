"""Produce a pinned, local-only build of Hermes Browser Extension for the MSW desktop."""
import hashlib, io, json, re, shutil, sys, urllib.request, zipfile
from pathlib import Path, PurePosixPath

REV = 'a4058fa113269f3b0966abc192aaabb43f91b9a3'
DIGEST = 'a31df6c638361a69bb3a9238ab436cd5655afdaa6e163ed8a0ced8c85a234b70'
LICENSE_SHA = 'fc89498a79df0b0c741aa0e9ffb444947d408e780b4b0d2249685bb507dc9e44'
ROOT = Path(__file__).parent
def check(value):
    if not value:
        raise ValueError('Pinned extension validation failed')

def bundle(src, dest):
    with zipfile.ZipFile(src) as z:
        check(z.comment.decode('ascii')==REV and len(z.infolist())<2000)
        check(sum(i.file_size for i in z.infolist())<95000000)
        files={}
        for info in z.infolist():
            if info.is_dir():
                continue
            head, _, name=info.filename.partition('/')
            check(head in ('hermes-browser-extension-main','hermes-browser-extension-'+REV))
            check('/../' not in '/'+name+'/' and '\\' not in name and not name.startswith('/'))
            check(not (info.flag_bits&1) and info.external_attr >> 28 in (0,8))
            if name=='LICENSE':
                license_text=z.read(info)
            if not name.startswith('extension/'):
                continue
            rel=name[len('extension/'):]
            check(str(PurePosixPath(rel))==rel and rel not in files)
            files[rel]=z.read(info)
        check(hashlib.sha256(license_text).hexdigest()==LICENSE_SHA)
        check(len(files)==499)
        check(hashlib.sha256(b''.join(k.encode()+b'\0'+hashlib.sha256(files[k]).digest()
              for k in sorted(files,key=PurePosixPath))).hexdigest()==DIGEST)
    manifest=json.loads(files['manifest.json'])
    check(manifest['version']=='0.4.2' and manifest['manifest_version']==3)
    dest.mkdir(parents=True,exist_ok=False)
    for name,data in files.items():
        if not name.startswith(('_locales/','assets/','lib/','sidepanel.','sidepanel-themes.','context-menu-editor.')):
            continue
        path=dest/name
        path.parent.mkdir(exist_ok=True,parents=True)
        path.write_bytes(data)
    (dest/'LICENSE').write_bytes(license_text)
    for k in ['content_scripts','host_permissions','optional_permissions','web_accessible_resources','sidebar_action']:
        manifest.pop(k,None)
    manifest['key']=(ROOT/'msw.pub').read_text().strip()
    manifest['name']='Hermes Browser Extension · MSW'
    manifest['description']='Panel zgłoszeń MSW. Pracuje lokalnie na wpisanym lub ręcznie zaznaczonym tekście.'
    manifest['commands'].pop('_execute_sidebar_action',None)
    manifest['permissions']=['contextMenus','sidePanel','storage']
    manifest['action']['default_title']='Hermes MSW · Alt+H'
    manifest['content_security_policy']={'extension_pages':"default-src 'self'; script-src 'self'; object-src 'none'; frame-src 'none'; base-uri 'none'; form-action 'none'; connect-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'none';"}
    (dest/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False))
    # Load the Polish UI and the English fallback on the low-memory desktop.
    locales=dest/'lib/i18n-registry.mjs'
    locale_src=locales.read_text()
    locale_src=re.sub(r"import (?!enMessages|plMessages)([a-zA-Z]+Messages) from './locales/[^']+';",r"const \1 = {};",locale_src)
    locales.write_text(locale_src)
    js=files['sidepanel.js'].decode()
    start=js.index('subscribeLocale(() => {', js.index('async function runStartupReadiness()'))
    stop=js.index('void initializeUpdateFlow();',start)+len('void initializeUpdateFlow();')
    # Replace gateway discovery, remote updates and general tool bindings only.
    # Keep the upstream panel, templates, i18n, conversation rendering and composer.
    js=js[:start]+"""await chrome.storage.local.set({hermesBrowserLocale:'pl'});
await initI18n();
const {startMSW}=await import('./msw.mjs');
await startMSW({els,addMessage,remember:record=>messages.push(record),clear:()=>{messages=[];panelMessageThread?.reset();}});
"""+js[stop:]
    (dest/'sidepanel.js').write_text(js)
    html=files['sidepanel.html'].decode().replace('</head>','<link rel="stylesheet" href="msw.css"></head>')
    (dest/'sidepanel.html').write_text(html)
    for f in ('msw.mjs','msw.css','background.js'):
        shutil.copyfile(ROOT/f,dest/f)
    print('Verified Hermes Browser Extension 0.4.2, 499 files, MSW profile')

if __name__=='__main__':
    if len(sys.argv)>2:
        source=Path(sys.argv[2])
    else:
        with urllib.request.urlopen('https://codeload.github.com/abundantbeing/hermes-browser-extension/zip/'+REV,timeout=80) as r:
            source=io.BytesIO(r.read(55000000))
    bundle(source,Path(sys.argv[1]))
