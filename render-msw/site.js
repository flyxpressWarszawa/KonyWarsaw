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
