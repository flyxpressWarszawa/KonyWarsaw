import asyncio, os, secrets, hashlib, hmac, time, json
from pathlib import Path
from urllib.parse import urlparse
from aiohttp import web, ClientSession, ClientTimeout, WSMsgType

SECRET=os.environ.get('DESKTOP_SECRET','')
COOKIE=hmac.new(SECRET.encode(),b'hermes-desktop-session',hashlib.sha256).hexdigest()
PROCS=[]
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
    ready=len(PROCS)==5 and all(p.returncode is None for p in PROCS)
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
    r=web.HTTPFound('/vnc.html?autoconnect=1&resize=scale&path=websockify')
    r.set_cookie('hermes_session',COOKIE,secure=True,httponly=True,samesite='Strict',max_age=28800)
    r.headers['Referrer-Policy']='no-referrer'
    r.headers['Cache-Control']='no-store'
    return r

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
        if action=='screenshot': out=await cdp(tab,'Page.captureScreenshot',{'format':'jpeg','quality':70})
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

async def socket(request):
    client=web.WebSocketResponse(protocols=['binary']);await client.prepare(request)
    async with ClientSession() as session:
        async with session.ws_connect('http://127.0.0.1:6081/',protocols=['binary']) as remote:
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

async def startup(app):
    if len(SECRET)<32: raise RuntimeError('DESKTOP_SECRET required')
    cmds=[['Xvfb',':99','-screen','0','1280x800x24','-nolisten','tcp'],['openbox'],['chromium','--no-sandbox','--disable-dev-shm-usage','--disable-gpu','--no-first-run','--disable-background-networking','--disable-sync','--remote-debugging-address=127.0.0.1','--remote-debugging-port=9222','--user-data-dir=/tmp/hermes-profile','--window-size=1280,800','https://www.google.com/'],['x11vnc','-display',':99','-localhost','-forever','-shared','-nopw','-rfbport','5900','-quiet'],['websockify','127.0.0.1:6081','127.0.0.1:5900']]
    for cmd in cmds:
        PROCS.append(await asyncio.create_subprocess_exec(*cmd,stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.DEVNULL));await asyncio.sleep(1)

async def cleanup(app):
    for p in reversed(PROCS):
        if p.returncode is None:p.terminate()
    await asyncio.gather(*(p.wait() for p in PROCS),return_exceptions=True)

app=web.Application(middlewares=[gate],client_max_size=18000)
app.router.add_get('/health',health);app.router.add_get('/',home);app.router.add_post('/session',session)
app.router.add_get('/launch',launch);app.router.add_post('/api',api);app.router.add_get('/websockify',socket)
app.router.add_static('/', '/usr/share/novnc/',show_index=False)
app.on_startup.append(startup);app.on_cleanup.append(cleanup)
if __name__=='__main__':web.run_app(app,host='0.0.0.0',port=PORT,access_log=None)
