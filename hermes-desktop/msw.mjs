import {redactSensitiveText,normalizeReadableWhitespace} from './lib/browser-context-protocol.mjs';
import {hasCredentialBearingUrl} from './lib/redaction.mjs';

export function qualify(raw,catalog){
  const s=raw.toLowerCase().replaceAll('ł','l').normalize('NFD').replace(/\p{M}/gu,'');
  if(!s||s.length>360||/\b(fotel|lodow[kc]|piekarnik|zamrazar|suszark|ekspres)/.test(s))return null;
  const groups=catalog.filter(c=>new RegExp(c.match[0]).test(s));
  if(new Set(groups.map(c=>c.label)).size!==1)return null;
  if(groups[0].label==='Serwis SPA i saun'&&!/\b(jacuzzi|saun|hydromasaz)/.test(s)
    && !(/\b(wann|bali|nieck)/.test(s)&&/\b(pomp|dysz|grz|filtr|obieg|sterown)/.test(s)))return null;
  const hits=groups.filter(c=>c.match.every(m=>new RegExp(m).test(s)));
  return hits.length===1?hits[0]:null;
}
const cleaned=s=>normalizeReadableWhitespace(redactSensitiveText(s))
  .replace(/\b[\w.+-]+@[\w.-]+\.\w+\b/g,'[e-mail]')
  .replace(/(?:\+?\d[ .()-]*){9,}/g,'[numer]')
  .replace(/https?:\/\/\S+/gi,u=>hasCredentialBearingUrl(u)?'[link]':'[adres]').slice(0,360);
function elem(tag,text='',cls=''){
  const el=document.createElement(tag);el.textContent=text;el.className=cls;return el;
}
export async function startMSW({els,addMessage,remember,clear}){
  const q=s=>document.querySelector(s);
  const list=await (await fetch(chrome.runtime.getURL('msw-catalog.json'))).json();
  if(list.length!==24)throw Error('MSW catalog not ready');
  const area=q('#appScroll'),box=els.input,log=els.messages,top=q('.topbar'),bottom=q('.bottom-dock');
  const brand=elem('div','','msw-brand'),logo=elem('img');logo.src='assets/icons/icon-48.png';logo.alt='';
  const brandText=elem('div','Hermes MSW');
  brandText.append(elem('small','BROWSER EXTENSION  /  0.4.2'));
  brand.append(logo,brandText);
  const reset=elem('button','Wyczyść','msw-reset');reset.type='button';reset.title='Wyczyść treść bieżącej rozmowy';
  top.replaceChildren(brand,reset);
  const intro=elem('section','','msw-intro');
  const status=elem('span','Tryb lokalny · 12 branż','msw-badge');
  intro.append(status,elem('h1','Czego dotyczy zgłoszenie?'),elem('p','Opisz jedną usterkę lub wybierz przykład. Hermes dobierze dwa pytania do klienta i listę dla serwisu.'));
  const quick=elem('div','','msw-samples');
  function fill(value){box.value=value;box.focus();box.dispatchEvent(new Event('input'))}
  for(const [i,title] of [[6,'Jacuzzi nie grzeje'],[4,'Zawias furtki'],[0,'Rynna przecieka']]){
    const b=elem('button',title);b.type='button';b.onclick=()=>fill(list[i].example);quick.append(b);
  }
  const select=elem('select');select.setAttribute('aria-label','Wybierz opis usterki');
  select.append(new Option('Wszystkie przykłady (24)',''));
  for(const s of [...list].sort((a,b)=>a.label.localeCompare(b.label,'pl')))select.append(new Option(s.label+' · '+s.example,s.example));
  select.onchange=()=>{if(select.value)fill(select.value);select.value=''};
  intro.append(quick,select,elem('small','W pełnym oknie Chromium użyj Alt + H, aby otworzyć panel boczny. Zaznaczony tekst możesz wstawić z menu pod prawym przyciskiem myszy.','msw-help'));
  area.replaceChildren(intro,log);
  const note=elem('div','Bez danych klientów. Treść pozostaje w tej przeglądarce.','msw-note');
  const footer=elem('div','','msw-submit');
  const submit=els.sendButton;submit.textContent='Dobierz pytania';submit.disabled=false;
  submit.removeAttribute('data-i18n');submit.setAttribute('aria-label',submit.textContent);
  const counter=elem('span','0 / 360');footer.append(counter,submit);
  box.maxLength=360;box.disabled=false;box.setAttribute('aria-label','Opis usterki');
  box.placeholder='Np. brama garażowa nie reaguje na pilota';box.removeAttribute('data-i18n-placeholder');
  els.composer.replaceChildren(box,footer);
  bottom.replaceChildren(els.composer,note);
  const main=q('main.shell');main.replaceChildren(top,area,bottom);
  const update=()=>{counter.textContent=box.value.length+' / 360';submit.disabled=!box.value.trim()};
  box.oninput=update;
  box.onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();els.composer.requestSubmit()}};
  const show=(role,text)=>{
    const {record,node}=addMessage(role,role==='user'?'…':text,{persist:false,entering:false,roleLabel:role==='user'?'Zgłoszenie':'Hermes MSW'});
    if(role==='user'){node.querySelector('.message-content').textContent=text;record.content=text}
    remember(record);
  };
  function render(text){
    const item=qualify(text,list);intro.hidden=true;
    show('user',text);
    const result=item?'**'+item.label+'**\n\n**Pytania do klienta**\n\n'+item.questions.map((v,i)=>(i+1)+'. '+v).join('\n')+
      '\n\n**Dla serwisu**\n\n'+item.checklist.map(x=>'- '+x).join('\n'):
      'Nie udało mi się dobrać jednej branży. Podaj nazwę urządzenia i konkretny objaw, np. „z klimatyzacji kapie woda”.';
    show('assistant',result);
    if(!item)intro.hidden=false;
    requestAnimationFrame(()=>{area.scrollTop=area.scrollHeight});
  }
  els.composer.onsubmit=e=>{
    e.preventDefault();const s=cleaned(box.value).trim();if(!s)return;
    render(s);fill('');
  };
  reset.onclick=async()=>{log.replaceChildren();clear();intro.hidden=false;fill('');await chrome.storage.session.remove('mswDraft')};
  const receive=async(draft)=>{
    if(draft?.until>Date.now()&&typeof draft.text==='string'&&!box.value.trim()){
      fill(cleaned(draft.text));await chrome.storage.session.remove('mswDraft');
    }
  };
  chrome.storage.onChanged.addListener((c,area)=>{if(area==='session'&&c.mswDraft?.newValue&&!document.hidden)void receive(c.mswDraft.newValue)});
  await receive((await chrome.storage.session.get('mswDraft')).mswDraft);
  document.body.className='msw';document.documentElement.lang='pl';document.title='Hermes MSW · 0.4.2';
  update();box.focus();
}
