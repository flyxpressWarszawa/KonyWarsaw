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
