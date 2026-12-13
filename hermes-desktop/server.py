import asyncio, os, secrets, hashlib, hmac, time, json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlparse
from aiohttp import web, ClientSession, ClientTimeout, WSMsgType

SECRET=os.environ.get('DESKTOP_SECRET','')
COOKIE=hmac.new(SECRET.encode(),b'hermes-desktop-session',hashlib.sha256).hexdigest()
PROCS=[]
PROFILE=TemporaryDirectory(prefix='msw-chromium-')
TICKETS={}
PORT=int(os.environ.get('PORT','10000'))
LOGIN='''<!doctype html><html lang="pl"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Okno Hermesa</title><style>body{font:18px system-ui;background:#102e29;color:#fff;max-width:560px;margin:12vh auto;padding:24px}input,button{box-sizing:border-box;font:inherit;width:100%;padding:14px;margin:10px 0;border-radius:8px}button{background:#ddecab}p{line-height:1.6}</style><h1>Przeglądarka Hermesa</h1><p>Prywatne okno Chromium. Na darmowym serwerze dane sesji mogą zniknąć po ponownym uruchomieniu.</p><form method="post" action="/session"><label>Klucz dostępu<input name="secret" type="password" autocomplete="off" required></label><button>Otwórz okno</button></form></html>'''

def authorized(request):
    bearer=request.headers.get('Authorization','').removeprefix('Bearer ')
    return (len(SECRET)>=32 and hmac.compare_digest(bearer,SECRET)) or (len(SECRET)>=32 and hmac.compare_digest(request.cookies.get('hermes_session',''),COOKIE))

def same_origin(request):
    origin=request.headers.get('Origin')
    return not origin or urlparse(origin).netloc==request.host

@web.middleware
async def gate(request,handler):
    if not same_origin(request): raise web.HTTPForbidden()
    if request.path not in ('/health','/session','/launch','/') and not authorized(request): raise web.HTTPUnauthorized()
    try: response=await handler(request)
    except (ValueError,KeyError,TypeError): return web.json_response({'error':'Nieprawidłowe parametry'},status=400)
    response.headers['Cache-Control']='no-store'
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['Referrer-Policy']='no-referrer'
    response.headers['X-Frame-Options']='DENY'
    return response

async def health(request):
    ready=len(PROCS)==3 and all(p.returncode is None for p in PROCS)
    return web.json_response({'ready':ready},status=200 if ready else 503)

async def home(request):
    if authorized(request): raise web.HTTPFound('/vnc.html?autoconnect=1&resize=scale&path=websockify')
    return web.Response(text=LOGIN,content_type='text/html')

async def session(request):
    await asyncio.sleep(.5)
    d=await request.post()
    if not hmac.compare_digest(str(d.get('secret','')),SECRET): raise web.HTTPUnauthorized()
    r=web.HTTPFound('/vnc.html?autoconnect=1&resize=scale&path=websockify')
    r.set_cookie('hermes_session',COOKIE,secure=True,httponly=True,samesite='Strict',max_age=28800)
    return r

def desktop_landing():
    # Finish the authenticated launch on our own origin. Keep Strict cookie
    # semantics through the cross-site handoff from the private workroom.
    nonce=secrets.token_hex(16)
    target='/vnc.html?autoconnect=1&resize=scale&path=websockify'
    html="""<!doctype html><html lang="pl"><meta charset="utf-8">
    <meta name="referrer" content="no-referrer"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>Pulpit MSW</title><p>Otwieranie pulpitu Hermesa…</p>
    <a href="/vnc.html?autoconnect=1&amp;resize=scale&amp;path=websockify">Przejdź do pulpitu</a>
    <script nonce="%s">history.replaceState(null,'','/');location.replace('%s')</script></html>"""%(nonce,target)
    r=web.Response(text=html,content_type='text/html')
    r.headers['Content-Security-Policy']="default-src 'none'; script-src 'nonce-"+nonce+"'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'"
    r.headers['Referrer-Policy']='no-referrer'
    r.headers['Cache-Control']='no-store'
    r.set_cookie('hermes_session',COOKIE,secure=True,httponly=True,samesite='Strict',max_age=28800)
    return r

async def launch(request):
    value=request.query.get('ticket','')
    parts=value.split('.')
    if len(parts)!=3: raise web.HTTPUnauthorized()
    stamp,nonce,signature=parts
    if not stamp.isdigit() or len(nonce)!=32 or abs(time.time()-int(stamp))>60: raise web.HTTPUnauthorized()
    expected=hmac.new(SECRET.encode(),(stamp+'.'+nonce).encode(),hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature,expected) or nonce in TICKETS: raise web.HTTPUnauthorized()
    for key in list(TICKETS):
        if TICKETS[key]<time.time()-120: del TICKETS[key]
    TICKETS[nonce]=time.time()
    return desktop_landing()

async def tabs():
    async with ClientSession(timeout=ClientTimeout(total=12)) as s:
        async with s.get('http://127.0.0.1:9222/json/list') as r:
            return [x for x in await r.json() if x.get('type')=='page']

async def cdp(tab,method,params=None):
    async with ClientSession(timeout=ClientTimeout(total=15)) as s:
        async with s.ws_connect(tab['webSocketDebuggerUrl']) as ws:
            await ws.send_json({'id':1,'method':method,'params':params or {}})
            async for msg in ws:
                if msg.type==WSMsgType.TEXT:
                    d=json.loads(msg.data)
                    if d.get('id')==1:
                        if 'error' in d: raise ValueError('CDP error')
                        return d.get('result',{})

async def api(request):
    d=await request.json(); action=d.get('action'); items=await tabs()
    if action=='tabs': return web.json_response({'tabs':[{k:t[k] for k in ('id','title','url')} for t in items]})
    tab=next((x for x in items if x['id']==d.get('tab')),None)
    if action=='open':
        url=d.get('url',''); parsed=urlparse(url)
        if parsed.scheme!='https' or parsed.username or parsed.password: raise ValueError()
        if tab: out=await cdp(tab,'Page.navigate',{'url':url})
        else:
            if len(items)>=3: return web.json_response({'error':'Limit trzech kart na darmowym serwerze'},status=409)
            out=await cdp(items[0],'Target.createTarget',{'url':url})
    else:
        if not tab: raise ValueError()
        if action=='screenshot':
            async with SHOT_LOCK:
                out=await cdp(tab,'Page.captureScreenshot',{'format':'jpeg','quality':68,'captureBeyondViewport':False})
        elif action=='reload': out=await cdp(tab,'Page.reload')
        elif action in ('back','forward'):
            history=await cdp(tab,'Page.getNavigationHistory'); index=history['currentIndex']+(-1 if action=='back' else 1)
            if not 0<=index<len(history['entries']): raise ValueError()
            out=await cdp(tab,'Page.navigateToHistoryEntry',{'entryId':history['entries'][index]['id']})
        elif action=='type':
            value=d.get('text','')
            if not isinstance(value,str) or len(value)>12000: raise ValueError()
            out=await cdp(tab,'Input.insertText',{'text':value})
        elif action=='click':
            x,y=d['x'],d['y']
            if not isinstance(x,(int,float)) or not isinstance(y,(int,float)) or not 0<=x<=1280 or not 0<=y<=800: raise ValueError()
            for kind in ('mousePressed','mouseReleased'): out=await cdp(tab,'Input.dispatchMouseEvent',{'type':kind,'x':x,'y':y,'button':'left','clickCount':1})
        elif action=='key':
            keys={'Enter':13,'Tab':9,'Escape':27,'Backspace':8,'ArrowDown':40,'ArrowUp':38,'PageDown':34,'PageUp':33}
            key=d['key']
            if key not in keys: raise ValueError()
            for kind in ('keyDown','keyUp'): out=await cdp(tab,'Input.dispatchKeyEvent',{'type':kind,'key':key,'windowsVirtualKeyCode':keys[key]})
        elif action=='close':
            if len(items)<2: raise ValueError()
            out=await cdp(tab,'Target.closeTarget',{'targetId':tab['id']})
        else: raise ValueError()
    return web.json_response({'ok':True,'result':out})

# The normal workroom uses screenshots. Start the two legacy desktop processes
# only for a live, authenticated noVNC viewer, and share them between viewers.
VNC_COMMANDS=[["x11vnc","-display",":99","-localhost","-forever","-shared","-nopw","-rfbport","5900","-quiet"],["websockify","127.0.0.1:6081","127.0.0.1:5900"]]
VIEWERS=0
BRIDGE=[]
BRIDGE_LOCK=asyncio.Lock()
SHOT_LOCK=asyncio.Lock()

async def spawn(cmd):
    return await asyncio.create_subprocess_exec(*cmd,env={k:v for k,v in os.environ.items() if k not in ('DESKTOP_SECRET','MSW_HBE_CATALOG')},stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.DEVNULL)

async def stop(group):
    children=group[:]
    group.clear()
    for p in reversed(children):
        if p.returncode is None:
            try: p.terminate()
            except ProcessLookupError: pass
    if not children: return
    try:
        await asyncio.wait_for(asyncio.gather(*(p.wait() for p in children),return_exceptions=True),3)
    except asyncio.TimeoutError:
        for p in children:
            if p.returncode is None:
                try: p.kill()
                except ProcessLookupError: pass
        await asyncio.gather(*(p.wait() for p in children),return_exceptions=True)

async def ensure_bridge():
    global VIEWERS
    async with BRIDGE_LOCK:
        if not BRIDGE or any(p.returncode is not None for p in BRIDGE):
            await stop(BRIDGE)
            try:
                for cmd in VNC_COMMANDS:
                    BRIDGE.append(await spawn(cmd))
                    await asyncio.sleep(.55)
                if any(p.returncode is not None for p in BRIDGE): raise web.HTTPServiceUnavailable()
            except BaseException:
                await stop(BRIDGE)
                raise
        VIEWERS+=1

async def release_bridge():
    global VIEWERS
    async with BRIDGE_LOCK:
        VIEWERS-=1
        if VIEWERS==0: await stop(BRIDGE)

async def socket(request):
    await ensure_bridge()
    try: return await bridge_socket(request)
    finally: await asyncio.shield(release_bridge())

async def bridge_socket(request):
    client=web.WebSocketResponse(protocols=['binary'])
    async with ClientSession() as session:
        for attempt in range(15):
            try:
                remote=await session.ws_connect('http://127.0.0.1:6081/',protocols=['binary'])
                break
            except OSError:
                if attempt==14: raise web.HTTPServiceUnavailable()
                await asyncio.sleep(.15)
        async with remote:
            await client.prepare(request)
            async def relay(src,dst):
                async for msg in src:
                    if msg.type==WSMsgType.BINARY: await dst.send_bytes(msg.data)
                    elif msg.type==WSMsgType.TEXT: await dst.send_str(msg.data)
                    else: break
            jobs=[asyncio.create_task(relay(client,remote)),asyncio.create_task(relay(remote,client))]
            await asyncio.wait(jobs,return_when=asyncio.FIRST_COMPLETED)
            for j in jobs:j.cancel()
            await asyncio.gather(*jobs,return_exceptions=True)
    return client

EXTENSION_URL="chrome-extension://lpkkeabhgbkcknfkpoljiadonjicccjg/sidepanel.html"
CATALOG_SHA="dd6466acc2f2c0e0d825a141efcceab16a0677a83b29a237e2d32021611a4030"
def install_local_panel(sample=None):
    # No access keys, profile files or user submissions in the extension.
    import shutil
    raw=os.environ.pop('MSW_HBE_CATALOG','') if sample is None else sample
    if not raw:
        return ["--disable-extensions"]
    if sample is None and hashlib.sha256(raw.encode()).hexdigest()!=CATALOG_SHA:
        raise ValueError("Invalid MSW questionnaire digest")
    catalog=json.loads(raw)
    if len(catalog)!=24: raise ValueError("Incorrect MSW catalog")
    root=Path(PROFILE.name)/'msw-extension'
    shutil.copytree('/opt/hermes-extension',root)
    (root/'msw-catalog.json').write_text(raw,encoding='utf8')
    return ['--disable-extensions-except='+str(root),'--load-extension='+str(root)]

async def open_panel(page):
    # Internal startup check only. No caller-supplied URL or script.
    await asyncio.sleep(1)
    for attempt in range(3):
        try:
            nav=await cdp(page,'Page.navigate',{'url':EXTENSION_URL})
            if nav and nav.get('errorText'):
                print("Retrying registration of local extension",attempt+1)
                await asyncio.sleep(2+attempt)
                continue
        except (TimeoutError,OSError,ValueError):
            pass
        for _ in range(30):
            await asyncio.sleep(.55)
            try:
                pages=await tabs()
            except (OSError,TimeoutError):
                continue
            if any(p['url']==EXTENSION_URL and p['title']=='Hermes MSW · 0.4.2' for p in pages):
                print('MSW local panel ready')
                return
        print('Panel not ready on pass',attempt+1)
    raise RuntimeError('Hermes Browser Extension startup failed')

async def startup(app, sample=None):
    if len(SECRET)<32: raise RuntimeError('DESKTOP_SECRET required')
    switches=install_local_panel(sample)
    cmds=[["Xvfb",":99","-screen","0","1280x800x24","-nolisten","tcp"],["openbox"],
          ["chromium","--no-sandbox","--disable-dev-shm-usage","--disable-gpu","--no-first-run","--disable-background-networking","--disable-sync","--remote-debugging-address=127.0.0.1","--remote-debugging-port=9222","--user-data-dir="+PROFILE.name,"--window-size=1100,720",*switches,"--disable-default-apps","--disable-component-update","--disable-features=BackForwardCache,Prerender2,OptimizationHints","--num-raster-threads=1","--disk-cache-size=8388608","--media-cache-size=4194304","--window-position=0,0","about:blank"]]
    for cmd in cmds:
        PROCS.append(await spawn(cmd))
        await asyncio.sleep(1)
    # Wait for Chromium before accepting requests. A local welcome page leaves
    # room for the first working tab without loading a search provider at boot.
    for _ in range(25):
        if any(p.returncode is not None for p in PROCS): break
        try:
            pages=await asyncio.wait_for(tabs(),1)
        except Exception:
            pages=[]
        if pages:
            if len(switches)==2:
                await open_panel(pages[0])
                return
            if pages[0].get('url')=='about:blank':
                try:
                    tree=await cdp(pages[0],'Page.getFrameTree')
                    welcome="""<!doctype html><html lang="pl"><meta charset="utf-8"><title>MSW · Start</title>
                    <style>body{background:#f1f6f5;color:#173c39;font:21px/1.5 system-ui;margin:9% auto;width:75%}
                    strong{color:#186148}h1{font-size:42px;letter-spacing:-1px;margin-bottom:16px}
                    a{color:#165a48}p{max-width:54ch}small{color:#476663}</style>
                    <strong>MSW / Hermes</strong><h1>Przeglądarka jest gotowa</h1>
                    <p>Wpisz publiczny adres w pasku nad kartą lub wybierz „Wznów pracę”. Możesz też otworzyć <a href="https://www.google.com/" rel="noreferrer">wyszukiwarkę Google</a> w tej karcie.</p>
                    <small>To wspólne okno. Dane logowania zachowaj w prywatnym sejfie.</small></html>"""
                    await cdp(pages[0],'Page.setDocumentContent',{'frameId':tree['frameTree']['frame']['id'],'html':welcome})
                except Exception:
                    pass
            return
        await asyncio.sleep(.35)
    await stop(PROCS)
    raise RuntimeError('Chromium unavailable at startup')

async def cleanup(app):
    await stop(BRIDGE)
    await stop(PROCS)
    # Chromium helpers can finish writing Preferences after their parent exits.
    import errno
    for wait in (.25,.4,.7,1,1.5):
        await asyncio.sleep(wait)
        try:
            PROFILE.cleanup()
            return
        except OSError as e:
            if e.errno not in (errno.ENOTEMPTY,errno.EBUSY): raise
    PROFILE.cleanup()

app=web.Application(middlewares=[gate],client_max_size=18000)
app.router.add_get('/health',health);app.router.add_get('/',home);app.router.add_post('/session',session)
app.router.add_get('/launch',launch);app.router.add_post('/api',api);app.router.add_get('/websockify',socket)
app.router.add_static('/', '/usr/share/novnc/',show_index=False)
app.on_startup.append(startup);app.on_cleanup.append(cleanup)
if __name__=='__main__':web.run_app(app,host='0.0.0.0',port=PORT,access_log=None)
