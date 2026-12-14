"""Build-time Chromium check using a temporary profile and a test-only access key."""
import asyncio, json, os
os.environ['DESKTOP_SECRET']='test-only-'+'x'*32
os.environ['MSW_BROWSER_CHAT_SECRET']='a'*64
os.environ['MSW_BROWSER_WAKE_URL']='https://fixture.invalid/msw-hermes-wake-v1.php'
import server

async def main():
    one={'label':'Test','match':['test'],'example':'test','questions':['Test 1?','Test 2?'],'checklist':['Item 1','Item 2']}
    fixture=[one]+[dict(one,match=['nomatch'])]*23
    try:
        await server.startup(None,json.dumps(fixture))
        panel=next(p for p in await server.tabs() if p['url']==server.EXTENSION_URL)
        result=await server.cdp(panel,'Runtime.evaluate',{'expression':"""(async()=>{
          const m=chrome.runtime.getManifest();
          if(m.version!=='0.4.2'||m.permissions.length!==13||!m.host_permissions.includes('file:///*')||!m.content_scripts||!m.optional_permissions.includes('webRequest')) return 'permissions';
          if(!document.querySelector('#composer')||!document.querySelector('#msw-tools')?.shadowRoot.querySelector('#read'))return 'panel';
          const prefs=await chrome.storage.local.get(['hermesBrowserSettings','hermesBrowserLocale']);
          if(prefs.hermesBrowserSettings.apiKey||prefs.hermesBrowserLocale!=='pl')return 'storage';
          const s=await fetch('http://127.0.0.1:8642/api/plugins/hermes-browser-extension/status');
          if(s.status!==401)return 'unauthenticated';
          const sw=await chrome.runtime.sendMessage({type:'HERMES_CONTROLLER_STATUS'}).catch(()=>null);
          if(!sw)return 'worker';
          return 'pass';
        })()""",'awaitPromise':True,'returnByValue':True})
        value=result.get('result',{}).get('value')
        if value!='pass': raise RuntimeError('Panel smoke test failed: '+str(value))
        print('MSW full 0.4.2 OK: Chromium, 13 permissions, service worker, Polish UI, anonymous access refused')
        import check_chat
        await check_chat.test(server,panel)
        from aiohttp import web
        site=web.Application()
        async def fixture_page(request):
            return web.Response(text='<!doctype html><title>MSW Fixture</title><h1>Rzeka Testowa</h1><a href="#end">Zobacz opis</a><p style="height:2200px">Serwis testowy</p><p id="end">Koniec</p>',content_type='text/html')
        site.router.add_get('/',fixture_page)
        runner=web.AppRunner(site)
        await runner.setup()
        await web.TCPSite(runner,'127.0.0.1',8890).start()

        async def evaluate(target,expr):
            try:
                v=await server.cdp(target,'Runtime.evaluate',{'expression':expr,'awaitPromise':True,'returnByValue':True})
                return v.get('result',{}).get('value')
            except (ValueError,TimeoutError,OSError):
                return None
        target=await server.cdp(panel,'Target.createTarget',{'url':'http://msw-fixture.test:8890/'})
        for _ in range(30):
            await asyncio.sleep(.2)
            page=next((p for p in await server.tabs() if p['id']==target['targetId']),None)
            if page and page['title']=='MSW Fixture':break
        else:raise RuntimeError('Fixture unavailable')
        root="document.querySelector('#msw-tools')?.shadowRoot"
        for _ in range(30):
            await asyncio.sleep(.25)
            if await evaluate(panel,root+".querySelector('#tabs').value"):break
        await evaluate(panel,root+".querySelector('#read').click()")
        reason=''
        for i in range(60):
            await asyncio.sleep(.4)
            reason=await evaluate(panel,root+".querySelector('pre').innerText.slice(0,1200)") or ''
            if 'Rzeka Testowa' in reason:break
            if reason and 'Łączenie' not in reason:break
        if 'Rzeka Testowa' not in reason:
            print('Isolated fixture read failed',reason[:330])
            raise RuntimeError('Browser read failed')
        print('Original companion and Chromium read the isolated page via WebSocket')
        await evaluate(panel,root+".querySelector('#down').click()")
        for i in range(25):
            await asyncio.sleep(.4)
            if await evaluate(page,'scrollY>0'):break
        else:
            print('Scroll response',await evaluate(panel,root+".querySelector('pre').innerText.slice(0,140)"))
            raise RuntimeError('Browser scroll failed')
        print('Original companion scrolled the isolated page')
        # Verify the schema menu and the extended route through actual form controls.
        tools=await evaluate(panel,root+".querySelector('#tools').options.length")
        if tools!=28:raise RuntimeError('Expected a prompt and 27 plugin actions, got '+str(tools))
        await evaluate(panel,"""(()=>{const root=document.querySelector('#msw-tools').shadowRoot;
          const select=root.querySelector('#tools');select.value='tab_snapshot';select.onchange();
          root.querySelector('pre').textContent='';
          root.querySelector('#run').click();
        })()""")
        for _ in range(35):
            await asyncio.sleep(.35)
            message=await evaluate(panel,root+".querySelector('pre').innerText.slice(0,1000)") or ''
            if 'Rzeka Testowa' in message or 'Serwis testowy' in message or 'Koniec' in message:break
        else:
            print('Advanced tool response',message[:90])
            raise RuntimeError('Advanced tools failed')
        print('27 local tool forms ready, real snapshot via advanced tools OK')
        await check_chat.actions(server,panel,page,evaluate)
        await runner.cleanup()
    finally:
        await server.cleanup(None)
if __name__=='__main__':asyncio.run(main())
