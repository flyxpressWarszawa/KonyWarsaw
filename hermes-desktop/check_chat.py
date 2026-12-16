"""Exercise the real Chromium composer in a disposable Docker build profile."""
import asyncio
from unittest.mock import patch

import central


async def test(server, panel):
    if server.SECRET != 'test-only-' + 'x'*32 or panel['url'] != server.EXTENSION_URL:
        raise RuntimeError('Only available in the isolated panel build test')

    async def read(expr):
        response = await server.cdp(panel, 'Runtime.evaluate', {
            'expression': expr, 'awaitPromise': True, 'returnByValue': True})
        return response.get('result', {}).get('value')

    calls = []

    async def fixture(messages):
        calls.append(messages)
        return 'Rzeka bursztynowa'

    # Dependency substitution exists only here, never via a production environment flag.
    with patch.object(central, 'configured', return_value=True), patch.object(central, 'infer', fixture):
        state = await read("""(()=>{
            const box=document.querySelector('#promptInput');
            if(!box||!document.querySelector('#composer'))return 'missing';
            box.value='Kolor rzeki';
            box.dispatchEvent(new Event('input',{bubbles:true}));
            document.querySelector('#composer').requestSubmit();
            return 'submitted';
        })()""")
        if state != 'submitted':
            raise RuntimeError('Native chat composer unavailable')
        for _ in range(60):
            await asyncio.sleep(.25)
            if await read("document.querySelector('#messages')?.innerText.includes('Rzeka bursztynowa')"):
                break
        else:
            raise RuntimeError('Native test chat reply missing, model calls=' + str(len(calls)))
        if calls != [[{'role': 'user', 'content': 'Kolor rzeki'}]]:
            raise RuntimeError('Unexpected data sent by browser chat adapter')
        await asyncio.sleep(.5)
        print('Native Chromium composer and text-only SSE response OK with in-process test model')


async def actions(server,panel,page,evaluate):
    import json, re
    if server.SECRET != 'test-only-' + 'x'*32:
        raise RuntimeError('Isolated test only')
    calls=[]
    async def fixture(messages):
        calls.append(messages)
        return 'tab_snapshot'
    async def send(prompt,marker,required=()):
        await asyncio.sleep(.8)
        state=await evaluate(panel,"""(()=>{
          const box=document.querySelector('#promptInput');
          if(!box||box.disabled)return false;
          box.value="""+json.dumps(prompt)+""";
          box.dispatchEvent(new Event('input',{bubbles:true}));
          document.querySelector('#composer').requestSubmit();return true;
        })()""")
        if not state:raise RuntimeError('Composer not ready')
        # SSE renders the tool receipt before the complete snapshot text.
        # Do not stop polling until the actual expected fixture is visible.
        for _ in range(100):
            await asyncio.sleep(.3)
            v=await evaluate(panel,"document.querySelector('#messages')?.innerText") or ''
            if marker in v and (not required or any(item in v for item in required)):return v
        print('Isolated chat response',v[-380:])
        raise RuntimeError('Missing chat receipt '+marker)
    with patch.object(central,'configured',return_value=True),patch.object(central,'infer',fixture):
        v=await send('AI: Odczytaj kartę','potwierdzone przez wtyczkę',
                     ('Rzeka Testowa','Serwis testowy','Koniec'))
        if 'tab_snapshot' not in v or 'Wybór Qwena' not in v or not any(
                i in v for i in ('Rzeka Testowa','Serwis testowy','Koniec')):
            print('Isolated read',v[-360:])
            raise RuntimeError('Missing fixture')
        print('Native agent chat to real companion snapshot OK with test classifier')
        await send('Przewiń w górę o 5000 pikseli','tab_scroll')
        await asyncio.sleep(.5)
        if not await evaluate(page,'scrollY===0'):raise RuntimeError('Chat scroll did not move page')
        v=await send('Kliknij @e1','Potwierdzam ')
        code=re.search(r'Potwierdzam ([0-9a-f]{6})',v)
        if not code:raise RuntimeError('Confirmation code not visible')
        await send('Anuluj '+code[1],'Anulowano')
        if not await evaluate(page,"!location.hash"):raise RuntimeError('Unapproved click')
        await send('Sprawdź stan kontekstu','context_id')
        await send('Pobierz kontekst','browser_get_context')
        await send('Sprawdź stan sterowania','observed_at')
        print('Native companion chat current context, single-use retrieval and controller metadata OK')
        await send('Wyczyść kontekst przeglądarki','browser_clear_context')
        for _ in range(45):
            await asyncio.sleep(.25)
            v=await evaluate(panel,"document.querySelector('#messages').innerText") or ''
            token=re.findall(r'Potwierdzam ([0-9a-f]{6})',v.rsplit('browser_clear_context',1)[-1])
            if token and token[-1]!=code[1]:break
        else:
            print('Isolated confirmation text',v[-320:])
            raise RuntimeError('Missing distinct approval')
        await send('Potwierdzam '+token[-1],'Wtyczka nie udostępnia już kontekstu')
        print('Native chat accepted confirmation and local clear OK')
        if len(calls)!=1 or any(i in json.dumps(calls) for i in ('msw-fixture','Rzeka Testowa','Serwis testowy','Koniec')):
            raise RuntimeError('Unexpected model payload')
        print('Native agent chat real scroll, approval, cancellation, page isolation OK')
