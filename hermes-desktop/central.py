"""One private, short-lived job. Only the MSW worker can claim or finish it."""
import asyncio
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from aiohttp import web, ClientSession, ClientTimeout

KEY=os.environ.pop('MSW_BROWSER_CHAT_SECRET','').encode()
SIGNAL=os.environ.pop('MSW_BROWSER_WAKE_URL','')
waiting=None
seen={}
ROUTES=('/bridge/v1/claim','/bridge/v1/finish')

def configured():
    return bool(re.fullmatch(rb'[a-f0-9]{64}',KEY) and re.fullmatch(r'https://[a-z0-9.-]+/msw-hermes-wake-v1[.]php',SIGNAL))

def mac(blob):
    return hmac.new(KEY,blob,'sha256').hexdigest()

async def wake(ident):
    data=(str(int(time.time()))+'.'+ident).encode()
    body=data+b'.'+mac(b'wake:'+data).encode()
    # Only a timestamp, random nonce and signature cross the notification channel.
    async with ClientSession(timeout=ClientTimeout(total=7),trust_env=False) as session:
        async with session.post(SIGNAL,data=body,allow_redirects=False,
                                headers={'X-MSW-Wake':mac(b'wake-POST')}) as r:
            if r.status!=200 or (await r.content.read(8))!=b'ok':
                raise RuntimeError('wake unavailable')

async def infer(messages):
    global waiting
    if not configured() or waiting is not None:raise RuntimeError('unavailable')
    ident=secrets.token_hex(12)
    event=asyncio.get_running_loop().create_future()
    waiting={'id':ident,'messages':messages,'event':event,'lease':None}
    try:
        for i in range(2):
            try:
                await wake(ident)
                break
            except Exception:
                if i==1:
                    print('MSW-CHAT wake unavailable')
                    raise RuntimeError('wake unavailable') from None
                await asyncio.sleep(.5)
        try:
            answer=await asyncio.wait_for(event,150)
        except asyncio.TimeoutError:
            print('MSW-CHAT timeout',ident[:8],bool(waiting['lease']))
            raise RuntimeError('timeout') from None
        if not answer:raise RuntimeError('inference unavailable')
        return answer
    finally:
        waiting=None
        if not event.done():event.cancel()

async def transfer(request):
    if not configured() or request.method!='POST' or request.headers.get('Origin') or request.query_string:
        raise web.HTTPForbidden()
    if request.content_length is None or request.content_length>40000:
        raise web.HTTPBadRequest()
    tag=request.headers.get('X-MSW-Tag','')
    sig=request.headers.get('X-MSW-MAC','')
    action=request.path.rsplit('/',1)[1]
    now=time.time()
    if not re.fullmatch(r'\d{10}\.[a-f0-9]{32}',tag) or abs(now-int(tag[:10]))>50 or not re.fullmatch(r'[a-f0-9]{64}',sig):
        raise web.HTTPUnauthorized()
    raw=await request.read()
    if not hmac.compare_digest(mac((action+'|'+tag+'|').encode()+raw),sig):
        raise web.HTTPUnauthorized()
    for prior in list(seen):
        if seen[prior]+120<now:del seen[prior]
    if tag in seen:raise web.HTTPForbidden()
    seen[tag]=now
    try:
        data=json.loads(raw)
        if not isinstance(data,dict):raise ValueError
    except (ValueError,RecursionError):raise web.HTTPBadRequest() from None
    out={}
    current=waiting
    if current and current['id']==data.get('id') and not current['event'].done():
        if action=='claim' and not current['lease']:
            current['lease']=secrets.token_hex(16)
            out={k:current[k] for k in ('id','lease','messages')}
            print('MSW-CHAT claimed',current['id'][:8])
        elif action=='finish' and current['lease'] and current['lease']==data.get('lease'):
            answer=data.get('answer','')
            if not isinstance(answer,str) or len(answer)>6000:raise web.HTTPBadRequest()
            answer.encode('utf8')
            current['event'].set_result(answer.strip())
            out={'accepted':True}
            print('MSW-CHAT completed',current['id'][:8],bool(answer.strip()))
    payload=json.dumps(out,ensure_ascii=False,separators=(',',':')).encode()
    head={'X-MSW-MAC':mac(('response|'+tag+'|').encode()+payload),'Cache-Control':'no-store'}
    return web.Response(body=payload,headers=head,content_type='application/json')
