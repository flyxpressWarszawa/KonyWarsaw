// Extra controls for a full-page panel running beside the local MSW companion.
// Session keys never enter the UI or URLs. Only a person can pick a tab to control.
export async function mountDesktopTools({get,attach,stop,status,api,open}) {
  const host=document.createElement('div');
  host.id='msw-tools';
  const root=host.attachShadow({mode:'open'});
  root.innerHTML='<style>'+
    ':host{display:block;position:relative;z-index:5;color:#e9f8ef;background:#123c38;font:13px/1.4 system-ui}*{box-sizing:border-box}'+
    'nav,section{display:flex;align-items:center;gap:7px;flex-wrap:wrap}nav{padding:8px 12px}b{letter-spacing:.08em}small{color:#c6e9dc;font-size:12px;margin-right:auto}'+
    'button,select,input,a{border:1px solid #729890;background:#1e524c;color:#fff;font:inherit;border-radius:6px;padding:5px 9px;text-decoration:none;cursor:pointer;max-width:100%}'+
    'button:hover,a:hover{background:#336f68}button:disabled{opacity:.55;cursor:wait}select{flex:1;min-width:140px;max-width:330px}input{background:white;color:#163d36;cursor:text}'+
    '#read{background:#d7efac;color:#163e34;font-weight:650}aside{position:absolute;top:100%;left:0;right:0;max-height:56vh;overflow:auto;background:#f2faf6;color:#183d36;padding:12px 16px;box-shadow:0 6px 14px #0003;border-bottom:1px solid #a3bfb4}'+
    'pre{font:13px/1.45 ui-monospace,monospace;white-space:pre-wrap;overflow-wrap:anywhere;margin:12px 0 0}#ref{width:7em}#value{flex:1;min-width:10em}[hidden]{display:none!important}'+
    '</style><nav><b>MSW</b><small id="state">Łączenie…</small><select id="tabs" aria-label="Karta do podłączenia"></select><button id="refresh" title="Odśwież listę kart">↻</button>'+
    '<button id="read">Odczytaj kartę</button><button id="more">Sterowanie</button><a id="forms" href="msw-dispatch.html" target="_blank" rel="noopener" hidden>Zgłoszenia</a><button id="gateway">Połączenia</button></nav>'+
    '<aside hidden><section><button id="close">Zwiń</button><button id="list">Lista kart</button><button id="up">W górę</button><button id="down">W dół</button><button id="off">Odłącz</button>'+
    '<input id="ref" placeholder="@e1" aria-label="Numer elementu" maxlength="18"><button id="click">Kliknij</button><input id="value" placeholder="Tekst do wpisania" aria-label="Tekst do wpisania" maxlength="240" autocomplete="off"><button id="type">Wpisz</button></section><pre role="status"></pre></aside>';
  document.body.prepend(host);
  const q=s=>root.querySelector(s);
  const shell=document.querySelector('main.shell');
  new ResizeObserver(()=>shell.style.height='calc(100dvh - '+host.offsetHeight+'px)').observe(host);
  const pane=q('aside'),output=q('pre'),tabs=q('#tabs');
  const show=s=>{const old=q('aside img');if(old){old.hidden=true;old.removeAttribute('src')}pane.hidden=false;output.textContent=String(s).slice(0,55000)};
  const local=()=>get().gatewayUrl?.replace(/\/$/,'')==='http://127.0.0.1:8642';
  const pinned=Number(new URLSearchParams(location.search).get('tabId'))||0;
  const web=t=>/^https?:\/\//i.test(t?.url||'')&&!!t.id;
  const linked=local()&&await fetch('http://127.0.0.1:8642/health',{redirect:'error'}).then(r=>r.json()).then(x=>x.chat===true).catch(()=>false);
  const label=linked?'Qwen MSW · 27 narzędzi':'Narzędzia lokalne · bez czatu AI';
  q('#state').title=linked?'Wpisz „Narzędzia” w czacie. Qwen może wybrać narzędzie. Treść strony i wynik polecenia pozostają na pulpicie.':'';
  let active=false;
  const refresh=async()=>{
    const saved=Number(tabs.value)||pinned;
    const rows=(await chrome.tabs.query({currentWindow:true})).filter(web);
    tabs.replaceChildren(new Option(rows.length?'Wybierz kartę…':'Otwórz stronę w kolejnej karcie',''));
    for(const t of rows)tabs.add(new Option((t.title||new URL(t.url).hostname).slice(0,70),String(t.id)));
    if(rows.some(t=>t.id===saved))tabs.value=String(saved);
    else if(rows.length===1&&!pinned)tabs.value=String(rows[0].id);
    if(!active)q('#state').textContent=local()?label:'Panel Hermesa';
    const extras=q('#advanced');if(extras)extras.hidden=!local();
  };
  q('#refresh').onclick=refresh;
  for(const ev of [chrome.tabs.onCreated,chrome.tabs.onRemoved,chrome.tabs.onUpdated]){
    ev.addListener(()=>{clearTimeout(host.timer);host.timer=setTimeout(refresh,300)});
  }
  q('#close').onclick=()=>{pane.hidden=true};
  q('#more').onclick=()=>{if(!pane.hidden)pane.hidden=true;else show(output.textContent||'Otwórz stronę w nowej karcie i wybierz „Odczytaj kartę”. Przy klikaniu i wpisywaniu użyj identyfikatora elementu z odczytu. Potwierdzaj działania w panelu Hermesa.')};
  q('#gateway').onclick=()=>{pane.hidden=true;open()};
  q('#off').onclick=async()=>{await stop();active=false;await refresh();show('Sterowanie wyłączone.')};
  const invoke=async(tool,extra={})=>{
    if(!local())throw Error('Dla innego połączenia użyj narzędzi w panelu Hermesa.');
    const id=Number(tabs.value);
    if(!id)throw Error('Otwórz stronę w drugiej karcie tego okna i wybierz ją na liście u góry.');
    const target=await chrome.tabs.get(id);
    if(!web(target))throw Error('Wybrana karta jest niedostępna.');
    const here=await chrome.tabs.getCurrent();
    if(here&&!here.active)await chrome.tabs.update(here.id,{active:true});
    if(here && pinned!==id){
      if(tool!=='tab_snapshot')throw Error('Najpierw wybierz „Odczytaj kartę”.');
      sessionStorage.setItem('mswRead',JSON.stringify({id,url:target.url,at:Date.now()}));
      location.replace('sidepanel.html?panel=tab&tabId='+id);
      return;
    }
    if(!here&&!target.active)throw Error('Najpierw otwórz wybraną kartę lub użyj głównego okna Hermesa.');
    const before=await status();
    if(!before?.leasedTabIds?.includes(id)||!before.connected){
      if(tool!=='tab_snapshot')throw Error('Najpierw wybierz „Odczytaj kartę”.');
      document.querySelector('#browserControlScopeInput').value='this-tab';
      await attach();
    }
    let after=await status();
    for(let i=0;i<8&&!after?.connected;i++){await new Promise(r=>setTimeout(r,260));after=await status()}
    if(!after?.leasedTabIds?.includes(id)||!after.connected)throw Error('Nie udało się podłączyć karty. '+(after?.lastConnectFailure?.reason||(after?.connected?'Brak przypisania':'Brak połączenia')));
    if(after.leasedTabIds.length!==1)throw Error('Wybierz jedną kartę do sterowania.');
    active=true;
    q('#state').textContent=linked?'Qwen · karta podłączona':'Karta podłączona · bez czatu AI';
    if(tool==='tab_click'||tool==='tab_type')pane.hidden=true;
    const r=await api('/msw/read',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({session_id:get().sessionId,tool,...extra})});
    if(!r.ok){const d=await r.json().catch(()=>({}));throw Error('Błąd narzędzia ('+r.status+'). '+(d.error||'Sprawdź kartę.'))}
    const data=await r.json(),v=data.result??data;
    return typeof v==='string'?v:v?.text??JSON.stringify(v,null,2);
  };
  async function run(btn,name,extra={}){
    if(btn.disabled)return;
    btn.disabled=true;
    show('Łączenie z kartą…');
    try{const answer=await invoke(name,extra);if(answer!==undefined)show(answer)}
    catch(e){show(e.message)}
    finally{btn.disabled=false}
  }
  for(const [id,name] of Object.entries({read:'tab_snapshot',up:'scroll_up',down:'scroll_down',list:'tab_list',click:'tab_click',type:'tab_type'})){
    const btn=q('#'+id);
    btn.onclick=()=>{
      const args={};
      if(id==='click'||id==='type')args.ref=q('#ref').value.trim();
      if(id==='type'){args.text=q('#value').value;q('#value').value=''}
      void run(btn,name,args);
    };
  }
  await refresh();
  q('#forms').hidden=!(await fetch(chrome.runtime.getURL('msw-catalog.json')).catch(()=>null))?.ok;
  document.documentElement.dataset.mswReady='1';
  // Native tool schemas come from the pinned plugin. No page or model text is executed.
  const names={
    tab_snapshot:'Odczytaj stronę',tab_screenshot:'Zrzut ekranu',tab_list:'Lista kart',
    tab_activate:'Pokaż kartę',tab_create:'Utwórz kartę',tab_close:'Zamknij kartę',
    tab_group:'Zgrupuj karty',tab_ungroup:'Rozgrupuj karty',tab_navigate:'Przejdź do adresu',
    tab_back:'Wstecz',tab_scroll:'Przewiń',tab_scroll_to:'Przewiń do elementu',
    tab_click:'Kliknij',tab_drag:'Przeciągnij',tab_fill:'Wypełnij pole',tab_hover:'Wskaż element',
    tab_press:'Naciśnij klawisz',tab_select:'Wybierz opcję',tab_type:'Wpisz tekst',tab_batch:'Seria akcji',
    browser_context_status:'Stan kontekstu',browser_get_context:'Pobierz kontekst',
    browser_clear_context:'Wyczyść kontekst',browser_event_log:'Dziennik zdarzeń',
    browser_control_status:'Stan sterowania',browser_context_journal:'Historia kontekstu',
    browser_text_utility:'Narzędzia tekstowe'
  };
  const labels={context_id:'Identyfikator kontekstu',action:'Operacja',text:'Tekst',compare_text:'Tekst porównawczy',
    tab_id:'Numer karty',tab_ids:'Numery kart',limit:'Limit',url:'Adres HTTPS',actions:'Lista akcji JSON',
    full:'Pełna treść',clear:'Wyczyść pole',stop_on_error:'Przerwij przy błędzie',ref:'Element',to_ref:'Cel',
    key:'Klawisz',modifiers:'Klawisze dodatkowe',direction:'Kierunek',amount:'Piksele',value:'Wartość'};
  const row=document.createElement('section');
  row.id='advanced';row.style.marginTop='10px';
  row.innerHTML='<select id="tools" aria-label="Narzędzia wtyczki"><option value="">Wszystkie narzędzia</option></select><section id="fields"></section><button id="run" hidden>Wykonaj</button><button id="insert" hidden>Wstaw do czatu</button><button id="example">Przykład AI</button><button id="shot">Pokaż zrzut</button>';
  const pic=document.createElement('img');
  pic.style.maxWidth='100%';pic.alt='Zrzut podłączonej karty';pic.hidden=true;
  output.before(row);output.after(pic);
  const pick=q('#tools'),fields=q('#fields'),launch=q('#run');
  const fill=text=>{
    if(!local())return;
    const box=document.querySelector('#promptInput');
    if(!box||box.value.trim())return show('Dokończ najpierw wiadomość w czacie.');
    pane.hidden=true;
    box.value=text;
    box.dispatchEvent(new Event('input',{bubbles:true}));
    box.focus();
  };
  document.querySelector('#composer').addEventListener('submit',e=>{
    if(!local())return;
    if(pinned&&tabs.value&&Number(tabs.value)!==pinned){
      e.preventDefault();e.stopImmediatePropagation();
      return show('Wybrano inną kartę. Użyj „Odczytaj kartę”, żeby ją podłączyć.');
    }
    pane.hidden=true;
  },{capture:true});
  q('#example').onclick=()=>fill('AI: Pokaż listę kart');
  q('#shot').onclick=async()=>{
    if(!local())return;
    try{
      const res=await api('/msw/chat-shot/'+encodeURIComponent(get().sessionId));
      if(!res.ok)throw Error();
      const v=await res.json();
      if(!v.dataUrl?.startsWith('data:image/png;base64,'))throw Error();
      show('Zrzut karty');pic.src=v.dataUrl;pic.hidden=false;
      setTimeout(()=>{if(pic.getAttribute('src')===v.dataUrl){pic.hidden=true;pic.removeAttribute('src')}},120000);
    }catch{show('W tej rozmowie nie ma aktualnego zrzutu. Wpisz „Zrób zrzut ekranu”.')}
  };
  let schemas=[];
  const fillTools=async()=>{
    row.hidden=!local();
    if(row.hidden||schemas.length)return;
    const res=await api('/msw/tools');
    if(!res.ok)return;
    schemas=(await res.json()).tools;
    pick.options[0].textContent='Wszystkie narzędzia ('+schemas.length+')';
    for(const key of Object.keys(names)){
      if(schemas.some(s=>s.name===key))pick.add(new Option(names[key],key));
    }
  };
  const inputs=new Map();
  pick.onchange=()=>{
    inputs.clear();fields.replaceChildren();q('#insert').hidden=launch.hidden=!pick.value;
    if(!pick.value)return;
    const schema=schemas.find(s=>s.name===pick.value);
    for(const [key,p] of Object.entries(schema.parameters.properties||{})){
      if(key==='modifiers')continue;
      const wrap=document.createElement('label');
      wrap.textContent=(labels[key]||key)+(schema.parameters.required?.includes(key)?' * ':' ');
      const options=p.enum||(p.type==='boolean'?['tak','nie']:null);
      const input=document.createElement(options?'select':'input');
      if(key==='key')p.description='Enter, Tab, Escape, Home, End, PageUp, PageDown, Space, Backspace, Delete lub strzałki';
      if(options){
        input.add(new Option('—',''));
        for(const val of options)input.add(new Option(val,val));
      }else{
        if(['integer','number'].includes(p.type))input.type='number';
        input.style.width=(key==='url'||key==='actions'||key==='text')?'18em':'7em';
        input.placeholder=({tab_ids:'12, 15',modifiers:'Shift',ref:'@e1',to_ref:'@e2',key:'Enter',url:'https://…',actions:'[{"action":"scroll","direction":"down"}]'})[key]||'';
        input.autocomplete='off';
      }
      input.title=p.description||key;
      inputs.set(key,{p,input});wrap.append(input);fields.append(wrap);
    }
  };
  const perform=async(fromChat)=>{
    const tool=pick.value;
    if(!tool||!local()||launch.disabled)return;
    const args={};
    try{
      launch.disabled=true;
      for(const [key,{input,p}] of inputs){
        const s=input.value;
        if(!s)continue;
        if(p.type==='integer'||p.type==='number')args[key]=Number(s);
        else if(p.type==='boolean')args[key]=s==='tak';
        else if(key==='actions')args[key]=JSON.parse(s);
        else if(p.type==='array')args[key]=s.split(',').map(v=>key==='tab_ids'?Number(v):v.trim());
        else args[key]=s;
      }
      if(fromChat){fill('Narzędzie '+tool+' '+JSON.stringify(args));return}
      if(tool.startsWith('tab_')){
        const state=await status();
        if(!state?.connected||!state.leasedTabIds?.length)throw Error('Najpierw wybierz kartę i wciśnij „Odczytaj kartę”.');
        if(inputs.has('tab_id')&&!args.tab_id&&state.leasedTabIds.includes(Number(tabs.value)))args.tab_id=Number(tabs.value);
        pane.hidden=true;
      }
      const res=await api('/msw/tools',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({session_id:get().sessionId,tool,args})});
      const data=await res.json().catch(()=>({}));
      if(!res.ok)throw Error('Operacja niedostępna ('+(data.error||res.status)+'). Sprawdź połączenie i pola oznaczone gwiazdką.');
      const v=data.result;
      const src=v?.dataUrl||v?.image||v?.data_url||v?.image_data_url||v?.screenshot;
      if(typeof src==='string'&&src.startsWith('data:image/png;base64,')){
        show('Zrzut karty');pic.src=src;pic.hidden=false;
      }else show(typeof v==='string'?v:JSON.stringify(v,null,2));
      await refresh();
    }catch(e){show(e instanceof SyntaxError?'Sprawdź format JSON listy akcji.':e.message)}
    finally{launch.disabled=false}
  };
  launch.onclick=()=>perform(false);
  q('#insert').onclick=()=>perform(true);
  void fillTools().catch(()=>{row.hidden=true});
  const raw=sessionStorage.getItem('mswRead');
  sessionStorage.removeItem('mswRead');
  if(raw){
    const pending=JSON.parse(raw);
    if(pinned===pending.id&&pinned===Number(tabs.value)&&Date.now()-pending.at<180000&&(await chrome.tabs.get(pinned)).url===pending.url)await run(q('#read'),'tab_snapshot');
    else show('Strona się zmieniła. Wybierz ją ponownie.');
  }
}
