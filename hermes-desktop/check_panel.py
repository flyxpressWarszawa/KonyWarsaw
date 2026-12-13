"""Fail the Docker build before rollout if the extension cannot render or respond."""
import asyncio, json, os
os.environ['DESKTOP_SECRET']='test-only-'+'x'*32
import server

async def main():
    one={'label':'Test','match':['test'],'example':'test','questions':['Test 1?','Test 2?'],'checklist':['Item 1','Item 2']}
    fixture=[one]+[dict(one,match=['nomatch'])]*23
    try:
        await server.startup(None,json.dumps(fixture))
        panel=next(p for p in await server.tabs() if p['url']==server.EXTENSION_URL)
        # This script is fixed, runs only in the test profile, and touches no web sites.
        result=await server.cdp(panel,'Runtime.evaluate',{'expression':"""(async()=>{
          const m=chrome.runtime.getManifest();
          if(m.version!=='0.4.2'||m.permissions.slice().sort().join()!=='contextMenus,sidePanel,storage'||m.host_permissions||m.content_scripts) return 'permissions';
          const q=s=>document.querySelector(s);
          q('#promptInput').value='test';
          q('#promptInput').dispatchEvent(new Event('input'));
          q('#composer').requestSubmit();
          await new Promise(r=>setTimeout(r,220));
          if(!q('#messages').innerText.includes('Test 2?')) return 'missing reply';
          q('.msw-reset').click();
          if(q('#messages').innerText.trim())return 'clear';
          return 'pass';
        })()""",'awaitPromise':True,'returnByValue':True})
        value=result.get('result',{}).get('value')
        if value!='pass': raise RuntimeError('Panel smoke test failed: '+str(value))
        print('MSW panel 0.4.2 OK: Chromium, permissions, reply, reset')
    finally:
        await server.cleanup(None)
if __name__=='__main__':asyncio.run(main())
