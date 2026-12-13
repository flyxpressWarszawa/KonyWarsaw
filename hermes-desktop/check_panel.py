"""Build-time Chromium check using a temporary profile and a test-only access key."""
import asyncio, json, os
os.environ['DESKTOP_SECRET']='test-only-'+'x'*32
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
    finally:
        await server.cleanup(None)
if __name__=='__main__':asyncio.run(main())
