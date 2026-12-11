'use strict';
const toggle=document.querySelector('.menu-toggle');
const nav=document.getElementById('main-nav');
function closeMenu(){if(!toggle||!nav)return;toggle.setAttribute('aria-expanded','false');nav.classList.remove('is-open');}
toggle?.addEventListener('click',()=>{const open=toggle.getAttribute('aria-expanded')!=='true';toggle.setAttribute('aria-expanded',String(open));nav?.classList.toggle('is-open',open);});
document.addEventListener('keydown',e=>{if(e.key==='Escape'){const hadOpen=toggle?.getAttribute('aria-expanded')==='true';closeMenu();document.querySelectorAll('.nav-services[open]').forEach(x=>x.open=false);if(hadOpen)toggle.focus();}});
nav?.querySelectorAll('a').forEach(a=>a.addEventListener('click',closeMenu));
document.addEventListener('click',e=>{if(!e.target.closest('.nav-services'))document.querySelectorAll('.nav-services[open]').forEach(x=>x.open=false);});
document.querySelectorAll('.quote').forEach(button=>button.addEventListener('click',()=>{closeMenu();const launcher=document.getElementById('msw-intake-launcher');if(launcher){launcher.click();return;}window.location.assign('https://msw-zgloszenia-klientow.mobilny-serwis.chatgpt.site/?source='+encodeURIComponent(location.hostname));}));
const search=document.getElementById('service-search');
const normalize=s=>s.toLocaleLowerCase('pl').normalize('NFD').replace(/[\u0300-\u036f]/g,'').replace(/ł/g,'l');
search?.addEventListener('input',()=>{const q=normalize(search.value.trim());let count=0;document.querySelectorAll('.searchable').forEach(card=>{const show=!q||normalize(card.dataset.search||'').includes(q);card.hidden=!show;if(show)count++;});const status=document.getElementById('search-count');if(status)status.textContent=q?'Liczba pasujących tematów: '+count+'. Wyniki w sekcjach usług i poradników powyżej.':'Wyszukiwarka filtruje powyższe usługi i poradniki.';});

document.querySelectorAll('[data-coverage-directory]').forEach(directory=>{
 const field=directory.querySelector('[data-location-search]');
 const county=directory.querySelector('[data-county-filter]');
 const status=directory.querySelector('[data-location-status]');
 const filter=()=>{
  const q=normalize(field?.value.trim()||'');let count=0;
  directory.querySelectorAll('[data-location-card]').forEach(card=>{
   const show=(!q||normalize(card.dataset.search||'').includes(q))&&(!county?.value||card.dataset.county===county.value);
   card.hidden=!show;if(show)count++;
  });
  if(status)status.textContent='Liczba pasujących lokalizacji: '+count+'.';
  const empty=directory.querySelector('[data-location-empty]');if(empty)empty.hidden=count!==0;
 };
 field?.addEventListener('input',filter);county?.addEventListener('change',filter);
});

document.querySelectorAll('.brief-planner').forEach(planner=>{
 const output=planner.querySelector('textarea');const send=planner.querySelector('[data-send-brief]');
 const status=planner.querySelector('[role="status"]');
 const refresh=()=>{
  const data=new FormData(planner),topics=data.getAll('topic');
  const area=data.get('area');
  const lines=['Dzień dobry, proszę o ustalenie zakresu i terminu prac MSW.',
   'Lokalizacja: '+planner.dataset.location+(area?' — obszar '+area:''),
   'Usługi: '+(topics.length?topics.join(', '):'do doprecyzowania'),
   (planner.dataset.objectLabel||'Obiekt')+': '+data.get('object'),'Etap: '+data.get('stage'),(planner.dataset.preparationLabel||'Przewody')+': '+data.get('cabling'),
   'Dokładny adres, opis potrzeb i zdjęcia przekażę prywatnie.',
   'Strona zgłoszenia: '+location.origin+planner.dataset.page];
  const value=lines.join('\n');if(output)output.value=value;
  if(send)send.href='https://wa.me/48570933114?text='+encodeURIComponent(value);
 };
 planner.addEventListener('change',()=>{refresh();if(status)status.textContent='Opis został zaktualizowany. Możesz go skopiować lub wysłać przez WhatsApp.';});
 planner.addEventListener('submit',event=>event.preventDefault());
 planner.querySelector('[data-copy-brief]')?.addEventListener('click',async()=>{
  try{
   if(!navigator.clipboard?.writeText)throw new Error('clipboard unavailable');
   await navigator.clipboard.writeText(output.value);
   if(status)status.textContent='Opis skopiowany. Wklej go w formularzu MSW i dodaj zdjęcia.';
  }catch{
   output.focus();output.select();
   if(status)status.textContent='Opis jest zaznaczony. Skopiuj go ręcznie i wklej w formularzu MSW.';
  }
 });
 refresh();
});
