"""Produce a pinned full build of Hermes Browser Extension for the MSW desktop."""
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
        plugin={}
        for info in z.infolist():
            if info.is_dir():
                continue
            head, _, name=info.filename.partition('/')
            check(head in ('hermes-browser-extension-main','hermes-browser-extension-'+REV))
            check('/../' not in '/'+name+'/' and '\\' not in name and not name.startswith('/'))
            check(not (info.flag_bits&1) and info.external_attr >> 28 in (0,8))
            if name=='LICENSE':
                license_text=z.read(info)
            if name.startswith('companion-plugin/'):
                rel=name.split('/',1)[1]
                check(str(PurePosixPath(rel))==rel and rel not in plugin)
                plugin[rel]=z.read(info)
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
    check(len(plugin)==24 and len(manifest['permissions'])==13)
    check(hashlib.sha256(b''.join(k.encode()+bytes([0])+hashlib.sha256(plugin[k]).digest()
              for k in sorted(plugin,key=PurePosixPath))).hexdigest()=='61660d8756e176e7b95e73b7e9a51cedc8fc5a54d5dba7ecf488f16423c9e2fb')
    companion=dest.parent/'hermes-companion'
    companion.mkdir(exist_ok=False)
    for folder,tree in [(dest,files),(companion,plugin)]:
        for name,data in tree.items():
            path=folder/name
            path.parent.mkdir(exist_ok=True,parents=True)
            path.write_bytes(data)
        (folder/'LICENSE').write_bytes(license_text)
    manifest['key']=(ROOT/'msw.pub').read_text().strip()
    (dest/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False))
    # Keep an optional, separate local questionnaire with no model dependency.
    js=files['sidepanel.js'].decode()
    start=js.index('subscribeLocale(() => {', js.index('async function runStartupReadiness()'))
    stop=js.index('void initializeUpdateFlow();',start)+len('void initializeUpdateFlow();')
    js=js[:start]+"""await chrome.storage.local.set({hermesBrowserLocale:'pl'});
await initI18n();
const {startMSW}=await import('./msw.mjs');
await startMSW({els,addMessage,remember:record=>messages.push(record),clear:()=>{messages=[];panelMessageThread?.reset();}});
"""+js[stop:]
    (dest/'msw-dispatch.js').write_text(js)
    html=files['sidepanel.html'].decode().replace('</head>','<link rel="stylesheet" href="msw.css"></head>')
    (dest/'msw-dispatch.html').write_text(html.replace('src="sidepanel.js"','src="msw-dispatch.js"'))
    # In a full-page workroom tab, the selected web tab owns the lease.
    main=files['sidepanel.js'].decode()
    a=main.index('async function refreshBrowserControlStatus()')
    b=main.index('async function detachBrowserControl()',a)
    check(main[a:b].count('await activeTab()')==3)
    main=main[:a]+main[a:b].replace('await activeTab()', '(isAttachedPanelResidency() ? await resolveAttachedPanelOwnerTab() : await activeTab())')+main[b:]
    prepare='    const browserControl = await resolveBrowserControlForTurn({ context, scope: turnContextScope, sessionId: runSessionId });'
    check(main.count(prepare)==1)
    main=main.replace(prepare,"""    if(settings.browserControlEnabled && settings.gatewayUrl.replace(/[/]$/,'')==='http://127.0.0.1:8642'
        && /^hermes-browser-extension-[0-9]{14}-[0-9a-f]{6}$/.test(runSessionId)){
      const ready=await apiFetch('/api/sessions',{method:'POST',body:JSON.stringify({msw_materialize:true,id:runSessionId})});
      if(!ready.ok)throw Error('Nie udało się przypisać karty do rozmowy.');
    }
"""+prepare)
    # While attached to the local adapter, pass the current permitted envelope.
    # Respect the upstream consent gate and chat-only mode.
    before='const contextDelivery = (turnOptions.forceFullContext || forceFullContextNextTurn)'
    check(main.count(before)==1)
    main=main.replace(before,"const contextDelivery = (turnOptions.forceFullContext || forceFullContextNextTurn || (settings.browserControlEnabled && settings.gatewayUrl.replace(/[/]$/,'')==='http://127.0.0.1:8642'))")
    ui=dest/'lib/browser-control-ui.mjs'
    ui.write_text(ui.read_text().replace('autoOpen: background,','autoOpen: true,')
        .replace("autoOpenKey: background ? String(pendingApproval.approvalId || '') : '',","autoOpenKey: String(pendingApproval.approvalId || ''),"))
    main+="""
import {mountDesktopTools} from './msw-tools.mjs';
await mountDesktopTools({get:()=>settings,
  attach:async()=>{
    // A newly pinned tab can begin as a draft. Pair a real server session before control.
    const response=await apiFetch('/api/sessions?limit=32');
    if(!response.ok)throw Error('Lokalna sesja jest niedostępna.');
    const known=(await response.json()).sessions;
    if(!known.some(row=>row.id===settings.sessionId)){
      const next=await apiFetch('/api/sessions',{method:'POST',body:JSON.stringify({source:'hermes_browser'})});
      if(!next.ok)throw Error('Nie udało się utworzyć sesji karty.');
      const row=(await next.json()).session;
      settings={...settings,sessionId:row.id,sessionTitle:row.title};
      await setPackedBrowserSettings(settings);
      if(settings.browserControlEnabled)await browserControlMessage('HERMES_CONTROLLER_SETTINGS_REFRESH');
    }
    return enableBrowserControl();
  },
  stop:detachBrowserControl, status:()=>browserControlMessage('HERMES_CONTROLLER_STATUS'), api:apiFetch,
  open:()=>openSettingsDialog({pane:'connections'})});
"""
    (dest/'sidepanel.js').write_text(main)
    (dest/'msw-init.html').write_text('<!doctype html><html lang="pl"><meta charset=utf-8><title>MSW</title><body>Łączenie z pulpitem…<script src="boot.js"></script><script src="msw-init.js"></script></body></html>')
    for f in ('msw.mjs','msw.css','msw-init.js','msw-tools.mjs'):
        shutil.copyfile(ROOT/f,dest/f)
    print('Verified Hermes Browser Extension 0.4.2, 499 browser files, 24 companion files, full MSW profile')

if __name__=='__main__':
    if len(sys.argv)>2:
        source=Path(sys.argv[2])
    else:
        with urllib.request.urlopen('https://codeload.github.com/abundantbeing/hermes-browser-extension/zip/'+REV,timeout=80) as r:
            source=io.BytesIO(r.read(55000000))
    bundle(source,Path(sys.argv[1]))
