import central
from phone_relay import PhoneRelay
import asyncio, os, secrets, hashlib, hmac, time, json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlparse
from aiohttp import web, ClientSession, ClientTimeout, WSMsgType

SECRET=os.environ.get('DESKTOP_SECRET','')
# Keep DirectAdmin credential out of Chromium and other child process environments.
DIRECTADMIN_KEY=os.environ.pop('MSW_DIRECTADMIN_KEY','')
relay=PhoneRelay(SECRET)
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
    # The iOS device can read a single bit, never invoke desktop controls.
    if request.path == '/iphone/v1/check': return await relay.poll(request)
    if request.path == '/iphone/v1/control': return await relay.control(request)
    if request.path in central.ROUTES: return await central.transfer(request)
    if not same_origin(request): raise web.HTTPForbidden()
    if request.path not in ('/health','/session','/launch','/') and not authorized(request): raise web.HTTPUnauthorized()
    try: response=await handler(request)
    except (ValueError,KeyError,TypeError): return web.json_response({'error':'Nieprawidłowe parametry'},status=400)
    response.headers['Cache-Control']='no-store'
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['Referrer-Policy']='no-referrer'
    response.headers['X-Frame-Options']='DENY'
    return response


# Stateless owner-only speech turns. The existing worker accepts text only.
# No access to Chromium actions, tools, phone calls or paid model fallbacks.
async def voice_turn(request):
    if (request.headers.get('Origin') or request.query_string or len(SECRET) < 32 or
        not hmac.compare_digest(request.headers.get('Authorization','').encode(),
                                ('Bearer '+SECRET).encode())):
        raise web.HTTPForbidden()
    if request.content_type!='application/json' or (request.content_length or 0)>14000:
        raise web.HTTPBadRequest()
    data=await request.json()
    if type(data) is not dict or set(data)!={'messages'}:
        raise web.HTTPBadRequest()
    msgs=data['messages']
    if type(msgs) is not list or len(msgs) not in (1,3,5,7,9):
        raise web.HTTPBadRequest()
    cleaned=[]
    for i,turn in enumerate(msgs):
        if (type(turn) is not dict or set(turn)!={'role','content'} or
                turn['role']!=('assistant' if i%2 else 'user') or
                type(turn['content']) is not str or len(turn['content'])>550 or
                not turn['content'].strip()):
            raise web.HTTPBadRequest()
        cleaned.append({'role':turn['role'],'content':turn['content'].strip()})
    cleaned[-1]['content']=('Rozmowa głosowa z właścicielem MSW. Odpowiedz tylko po polsku, '
      'w jednym lub dwóch krótkich zdaniach, bez formatowania. Nie wykonujesz czynności, '
      'nie ustalasz cen ani terminów. Pytanie: '+cleaned[-1]['content'])
    try:
        # central.infer uses only the signed private queue to the on-disk Qwen.
        answer=await asyncio.wait_for(central.infer(cleaned),timeout=65)
    except (RuntimeError,asyncio.TimeoutError):
        return web.json_response({'error':'voice_unavailable'},status=503)
    if not isinstance(answer,str) or not answer.strip() or '<think' in answer.lower():
        return web.json_response({'error':'voice_unavailable'},status=503)
    answer=' '.join(answer.split())
    if len(answer)>520:
        answer=answer[:515].rsplit(' ',1)[0]+'…'
    return web.json_response({'answer':answer,'engine':'msw-local-qwen3-v1'})

async def seohost_inventory():
    if not DIRECTADMIN_KEY or len(DIRECTADMIN_KEY)>1024:
        return {'verified':False,'reason':'not_configured'}
    from urllib.parse import parse_qsl
    from aiohttp import BasicAuth
    try:
        async with ClientSession(timeout=ClientTimeout(total=10),trust_env=False) as client:
            async with client.get('https://h105.seohost.pl:2222/CMD_API_SHOW_DOMAINS',
                                  auth=BasicAuth('srv130988',DIRECTADMIN_KEY),
                                  allow_redirects=False) as response:
                if response.status!=200:
                    return {'verified':False,'upstream_status':response.status}
                raw=bytearray()
                async for chunk in response.content.iter_chunked(8192):
                    raw.extend(chunk)
                    if len(raw)>262144:
                        raise ValueError('oversize')
                pairs=parse_qsl(raw.decode('utf-8'),strict_parsing=True,max_num_fields=1000)
                domains=[v for k,v in pairs if k=='list[]']
                import re
                if any(k=='error' and v!='0' for k,v in pairs) or not domains or len(set(domains))!=len(domains) or any(not re.fullmatch(r'[a-zA-Z0-9.-]{1,253}',d) for d in domains):
                    raise ValueError('invalid inventory')
                return {'verified':True,'account':'srv130988','domain_count':len(domains),
                    'ups_present':'serwis-ups.com.pl' in domains,
                    'cooling_present':'serwisurzadzenchlodniczych.pl' in domains,'write_verified':False}
    except Exception:
        return {'verified':False,'reason':'probe_failed'}

# Fixed, bounded file-manager calls; no arbitrary URL, file content or shell.
REPAIR_PATH='private/msw-hermes-repair'
REPAIR_DOMAINS=('serwis-ups.com.pl','serwisurzadzenchlodniczych.pl')
REPAIR_RECEIPT={'state':'not_run','write_verified':False}
REPAIR_PREPARE=os.environ.pop('MSW_SEOHOST_REPAIR_PREPARE','')=='20261216'
async def seohost_prepare_repair():
    from aiohttp import BasicAuth
    if not DIRECTADMIN_KEY:
        return {'state':'not_configured','write_verified':False}
    async def getstat(client,path):
        async with client.get('https://h105.seohost.pl:2222/api/filemanager/stat',
                              params={'path':path},allow_redirects=False) as r:
            if r.status==404:return None
            if r.status!=200:raise ValueError('stat_http_'+str(r.status))
            raw=bytearray()
            async for chunk in r.content.iter_chunked(8192):
                raw.extend(chunk)
                if len(raw)>262144:raise ValueError('oversize')
            data=json.loads(raw)
            info=data.get('info',{})
            if data.get('canonicalPath','').strip('/')!=path or info.get('name')!=path.rsplit('/',1)[-1] or info.get('symlink') is not False or info.get('type')!='dir':
                raise ValueError('unverified_directory')
            return True
    result={'state':'preflight','write_verified':False,'directories':{}}
    attempted=False
    try:
        inventory=await seohost_inventory()
        if not inventory.get('verified') or not inventory.get('ups_present') or not inventory.get('cooling_present'):
            return {'state':'inventory_unverified','write_verified':False}
        async with ClientSession(timeout=ClientTimeout(total=10),trust_env=False,
                                 auth=BasicAuth('srv130988',DIRECTADMIN_KEY)) as client:
            for domain in REPAIR_DOMAINS:
                try:
                    for path in ('domains','domains/'+domain,'domains/'+domain+'/public_html','domains/'+domain+'/public_html/wp-content','domains/'+domain+'/public_html/wp-content/plugins'):
                        if not await getstat(client,path):raise ValueError('missing_directory')
                    result['directories'][domain]='verified'
                except Exception:
                    result['directories'][domain]='unverified'
            if not all(x=='verified' for x in result['directories'].values()):
                result['state']='site_preflight_failed'
                return result
            if not await getstat(client,'private'):
                result['state']='private_parent_unverified'
                return result
            if await getstat(client,REPAIR_PATH):
                result['state']='private_directory_exists_write_not_tested'
                return result
            attempted=True
            async with client.post('https://h105.seohost.pl:2222/api/filemanager-actions/mkdir',
                                   json={'path':REPAIR_PATH},allow_redirects=False) as r:
                if r.status not in (200,201,204):raise ValueError('mkdir_failed')
            if not await getstat(client,REPAIR_PATH):raise ValueError('readback_failed')
            result.update(state='private_directory_created_readback',write_verified=True)
            return result
    except Exception:
        result['state']='uncertain_requires_reconciliation' if attempted else 'preflight_failed'
        return result

async def run_seohost_prepare():
    global REPAIR_RECEIPT
    from seohost_incidents import run
    REPAIR_RECEIPT=await seohost_prepare_repair()
    try:
        REPAIR_RECEIPT['incidents']=await run(DIRECTADMIN_KEY,repair=True)
    except Exception:
        REPAIR_RECEIPT['incidents']={'state':'diagnostics_unavailable'}
    # Only fixed statuses and known domain names, never provider body or secret.
    print('MSW-SEOHOST-PREPARE '+json.dumps(REPAIR_RECEIPT),flush=True)

async def seohost_probe(request):
    # Bearer only, no browser cookie, no caller-selected destination or command.
    if len(SECRET)<32 or not hmac.compare_digest(request.headers.get('Authorization',''),'Bearer '+SECRET):
        raise web.HTTPForbidden()
    if request.query_string or request.headers.get('Origin'):
        raise web.HTTPForbidden()
    result=await seohost_inventory()
    return web.json_response(result,status=200 if result['verified'] else 502)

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
    if action=='tabs':
        # Return only bounded non-secret proof to the existing authenticated tool.
        data={'tabs':[{k:t[k] for k in ('id','title','url')} for t in items]}
        if len(SECRET)>=32 and hmac.compare_digest(request.headers.get('Authorization',''),'Bearer '+SECRET):
            data['seohost']=await seohost_inventory()
            data['seohost_repair']=REPAIR_RECEIPT
        return web.json_response(data)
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
VNC_COMMANDS=[["x11vnc","-display",":99","-localhost","-forever","-shared","-nopw","-rfbport","5900","-quiet"]]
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
    # noVNC sends raw RFB bytes in binary WebSocket frames. Relay those frames
    # directly to the loopback VNC server; a second websockify daemon is not needed.
    last_error=None
    for attempt in range(20):
        try:
            reader,writer=await asyncio.open_connection('127.0.0.1',5900)
            break
        except OSError as exc:
            last_error=exc
            if attempt<19: await asyncio.sleep(.2)
    else:
        print('MSW-VNC TCP unavailable',type(last_error).__name__,getattr(last_error,'errno',None),flush=True)
        raise web.HTTPServiceUnavailable(text='Pulpit VNC jest chwilowo niedostepny')
    client=web.WebSocketResponse(protocols=['binary'],max_msg_size=8*1024*1024)
    try:
        await client.prepare(request)
        async def to_vnc():
            async for msg in client:
                if msg.type==WSMsgType.BINARY:
                    writer.write(msg.data)
                    await writer.drain()
                elif msg.type==WSMsgType.ERROR:
                    break
        async def to_browser():
            while True:
                data=await reader.read(65536)
                if not data: break
                await client.send_bytes(data)
        tasks=[asyncio.create_task(to_vnc()),asyncio.create_task(to_browser())]
        try:
            await asyncio.wait(tasks,return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks: task.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
    finally:
        writer.close()
        try: await asyncio.wait_for(writer.wait_closed(),2)
        except (OSError,asyncio.TimeoutError): pass
        if not client.closed: await client.close()
    return client

EXTENSION_ID='lpkkeabhgbkcknfkpoljiadonjicccjg'
BASE='chrome-extension://'+EXTENSION_ID+'/'
EXTENSION_URL=BASE+'sidepanel.html?panel=global'
CATALOG_SHA="dd6466acc2f2c0e0d825a141efcceab16a0677a83b29a237e2d32021611a4030"
LOCAL=None

def install_local_panel(sample,token):
    import shutil
    root=Path(PROFILE.name)/'msw-extension'
    shutil.copytree('/opt/hermes-extension',root)
    raw=os.environ.pop('MSW_HBE_CATALOG','') if sample is None else sample
    if raw and (sample is not None or hashlib.sha256(raw.encode()).hexdigest()==CATALOG_SHA):
        if len(json.loads(raw))==24:
            (root/'msw-catalog.json').write_text(raw,encoding='utf8')
    (root/'boot.js').write_text('globalThis.MSW_BOOT_TOKEN='+json.dumps(token)+';')
    return ['--disable-extensions-except='+str(root),'--load-extension='+str(root)]

async def open_panel(page):
    # Load a private extension document in the fresh profile. No URL carries a credential.
    await asyncio.sleep(1)
    for attempt in range(3):
        try:
            nav=await cdp(page,'Page.navigate',{'url':BASE+'msw-init.html'})
            if nav and nav.get('errorText'):
                await asyncio.sleep(2+attempt)
                continue
        except (TimeoutError,OSError,ValueError):
            pass
        for _ in range(65):
            await asyncio.sleep(.55)
            try:
                current=next((p for p in await tabs() if p['id']==page['id']),None)
                if not current: continue
                if current['title'].startswith('MSW init error'):
                    print(current['title'][:50]);break
                if current['url']!=EXTENSION_URL:continue
                ready=await cdp(current,'Runtime.evaluate',{'expression':"document.documentElement.dataset.mswReady==='1'",'returnByValue':True})
                if ready.get('result',{}).get('value'):
                    (Path(PROFILE.name)/'msw-extension'/'boot.js').unlink(missing_ok=True)
                    await cdp(current,'Page.bringToFront')
                    print('MSW full browser panel ready')
                    return
            except (OSError,TimeoutError,ValueError):
                continue
        print('Panel not ready on pass',attempt+1)
    raise RuntimeError('Hermes Browser Extension startup failed')

async def startup(app, sample=None):
    if len(SECRET)<32: raise RuntimeError('DESKTOP_SECRET required')
    global LOCAL
    from local_bridge import start
    token=secrets.token_urlsafe(36)
    LOCAL=await start(token,EXTENSION_ID)
    switches=install_local_panel(sample,token)
    if sample is not None: switches.extend(["--host-resolver-rules=MAP msw-fixture.test 127.0.0.1","--no-proxy-server"])
    cmds=[["Xvfb",":99","-screen","0","1280x800x24","-nolisten","tcp"],["openbox"],
          ["chromium","--no-sandbox","--force-prefers-reduced-motion","--disable-dev-shm-usage","--disable-gpu","--no-first-run","--disable-background-networking","--disable-sync","--remote-debugging-address=127.0.0.1","--remote-debugging-port=9222","--user-data-dir="+PROFILE.name,"--window-size=1100,720",*switches,"--disable-default-apps","--disable-component-update","--disable-features=BackForwardCache,Prerender2,OptimizationHints","--num-raster-threads=1","--disk-cache-size=8388608","--media-cache-size=4194304","--window-position=0,0","about:blank"]]
    for cmd in cmds:
        PROCS.append(await spawn(cmd))
        await asyncio.sleep(1)
    # Wait for a real tab before loading the profile.
    for _ in range(60):
        if any(p.returncode is not None for p in PROCS): break
        try:
            pages=await asyncio.wait_for(tabs(),1)
        except Exception:
            pages=[]
        page=next((p for p in pages if p.get('url')=='about:blank'),None)
        if page:
            await open_panel(page)
            if sample is None and REPAIR_PREPARE:
                app['seohost_prepare_task']=asyncio.create_task(run_seohost_prepare())
            return
        await asyncio.sleep(.35)
    await stop(PROCS)
    raise RuntimeError('Chromium unavailable at startup')

async def cleanup(app):
    global LOCAL
    task=app.get('seohost_prepare_task') if app is not None else None
    if task is not None and not task.done():
        task.cancel()
        await asyncio.gather(task,return_exceptions=True)
    if LOCAL is not None:
        await LOCAL.cleanup()
        LOCAL=None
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

app=web.Application(middlewares=[gate],client_max_size=40000)
for path in central.ROUTES: app.router.add_post(path,central.transfer)
app.router.add_post('/voice/v1/turn',voice_turn)
app.router.add_post('/iphone/v1/check',relay.poll)
app.router.add_post('/iphone/v1/control',relay.control)
app.router.add_get('/seohost/v1/probe',seohost_probe)
app.router.add_get('/health',health);app.router.add_get('/',home);app.router.add_post('/session',session)
app.router.add_get('/launch',launch);app.router.add_post('/api',api);app.router.add_get('/websockify',socket)
app.router.add_static('/', '/usr/share/novnc/',show_index=False)
app.on_startup.append(startup);app.on_cleanup.append(cleanup)
if __name__=='__main__':web.run_app(app,host='0.0.0.0',port=PORT,access_log=None)

