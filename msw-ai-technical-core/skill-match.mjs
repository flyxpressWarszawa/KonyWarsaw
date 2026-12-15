/**
 * MSW skill discovery: local, deterministic text-only matching.
 * No network, external execution, logging, credentials or customer persistence.
 * This is a candidate adapter; Hermes production integration is NOT implied.
 */
const MAX_QUERY = 3000;
const MAX_SKILLS = 20000;
const MAX_FIELD = 1500;

export function normalise(value) {
  if (typeof value !== 'string') return '';
  return value.toLocaleLowerCase('pl-PL')
    .replace(/[łŁ]/g, 'l')
    .normalize('NFD').replace(/[\u0300-\u036f]/g, '')
    .replace(/[^a-z0-9]+/g, ' ').trim().replace(/\s+/g, ' ');
}

function safeText(value) {
  return typeof value === 'string' && value.length <= MAX_FIELD ? value : '';
}

// Read-only compatibility layer for catalogue rows. A pinned URL is evidence of
// identity, not proof of licence, integrity, approval or installation.
export function adaptCatalogRecord(raw) {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
  const id = safeText(raw.id) || safeText(raw.slug) || safeText(raw.name);
  const slug = normalise(id).replaceAll(' ', '-');
  if (!slug) return null;
  let repo = safeText(raw.repo), sha = safeText(raw.sha), path = safeText(raw.path);
  const url = safeText(raw.url);
  let pinned = false;
  if (url) {
    try {
      const u = new URL(url);
      if (u.origin !== 'https://github.com' || u.username || u.password || u.search || u.hash) return null;
      const m = /^\/([A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+)\/blob\/([a-fA-F0-9]{40})\/(.+)$/.exec(u.pathname);
      if (!m || (repo && repo.toLowerCase() !== m[1].toLowerCase()) ||
          (sha && sha.toLowerCase() !== m[2].toLowerCase()) || (path && path !== m[3])) return null;
      [, repo, sha, path] = m;
      pinned = true;
    } catch { return null; }
  }
  const identity = pinned ? `${repo.toLowerCase()}\u0000${path}\u0000${sha.toLowerCase()}` :
    JSON.stringify([repo.toLowerCase(), path, sha.toLowerCase(), slug]);
  return {id, slug, repo, sha, path, identity, pinned, title:safeText(raw.title),
    description:safeText(raw.description), domain:safeText(raw.domain), license:safeText(raw.license)};
}

// Matching is deliberately conservative: one routing intent, a separate industry
// signal, and positive evidence for that intent in the candidate's metadata.
// No repositories, documents, endpoints or skills are ever executed.
const rx = (s) => new RegExp('(?:^| )' + '(?:' + s + ')' + '(?= |$)');
const has = (text, re) => re.test(text);
const p = {
  estimate: rx('kosztorys\\w*|wycen\\w*|estimate\\w*|quot(?:e|es|ation\\w*)|kalkulac\\w* koszt\\w*|koszt\\w* (?:wymian\\w*|napraw\\w*|robocizn\\w*)'),
  offer: rx('ofert\\w*|proposal\\w*'),
  scope: rx('zakres\\w*|scope\\w*'),
  review: rx('sprawdz\\w*|weryfik\\w*|zweryfik\\w*|kontrol\\w*|skontrol\\w*|ocen\\w*|przejrzyj|review\\w*|check\\w*|verif\\w*|audyt\\w*|audit\\w*|validat\\w*'),
  prior: rx('otrzym\\w*|przys[l]?al\\w*|przeslal\\w*|gotow\\w*|istniej\\w*|received|submitted|existing'),
  create: rx('przygot\\w*|oprac\\w*|tworz\\w*|stworz\\w*|wylicz\\w*|oblicz\\w*|zredaguj|napisz|draft\\w*|generat\\w*|creat\\w*|prepare|build\\w*'),
  repair: rx('napraw\\w*|usterk\\w*|awari\\w*|awaryjn\\w*|uszkodz\\w*|repair\\w*|diagnos\\w*|diagnoz\\w*|zdiagnoz\\w*|bled\\w*|blad|error\\w*|nie dziala|nie przechodz\\w*|nie wysyla\\w*|nie zapis\\w*|nie grzeje|403|500'),
  form: rx('formularz\\w*|form|forms'),
  intake: rx('zgloszen\\w*|intake|ticket\\w*'),
  accept: rx('przyjm\\w*|przyjeci\\w*|przyjec\\w*|przekaz\\w*|accept\\w*|intake|techniko\\w*|route\\w* request\\w*'),
  triage: rx('klasyfik\\w*|sklasyfik\\w*|priorytet\\w*|pilnosc\\w*|triage'),
  validation: rx('walid\\w*|validat\\w*|obslug\\w* bled\\w*|error handling|form handling|handling'),
  media: rx('zdjec\\w*|fotograf\\w*|photo\\w*|image\\w*|obraz\\w*|zalacz\\w*|upload\\w*'),
  upload: rx('przesyl\\w*|zalacz\\w*|upload\\w*'),
  crm: rx('baz\\w*|crm|przekaz\\w*'),
  cro: rx('konwers\\w*|cro|ux|optymaliz\\w*|upro\\w*|usprawn\\w*|pola'),
  popup: rx('popup|pop up|wyskakuj\\w*|pask\\w* kontakt\\w*'),
  seo: rx('seo|gsc|google search console|search console|pozycjon\\w*|widocznosc\\w* organiczn\\w*|indeks\\w* (?:stron\\w*|witryn\\w*|portal\\w*)|sitemap|robots txt'),
  sitemap: rx('sitemap|map\\w* (?:witryn\\w*|stron\\w*|serwis\\w*)|robots txt|crawlability|indeks\\w*'),
  local: rx('lokaln\\w*|programmatic|miejscowosc\\w*|dzielnic\\w*'),
  web: rx('stron\\w*|portal\\w*|witryn\\w*|podstron\\w*|website\\w*|web|site'),
  content: rx('tresc\\w*|tekst\\w*|opis\\w*|content'),
  redirects: rx('przekierow\\w*|redirect\\w*|301|302'),
  competitor: rx('konkurenc\\w*|konkurent\\w*|competitor\\w*'),
  alt: rx('tekst\\w* alternatywn\\w*|alt text|seo (?:obraz\\w*|image\\w*|zdjec\\w*)'),
  email: rx('e mail\\w*|email\\w*|mail\\w*|wiadomosc\\w*'),
  followup: rx('przypomn\\w*|follow up\\w*|followup\\w*'),
  reply: rx('odpowiedz\\w*|reklamac\\w*|reply\\w*|replies'),
  customer: rx('klient\\w*|customer\\w*|client\\w*'),
  invoice: rx('faktur\\w*|invoice\\w*'),
  payment: rx('platnos\\w*|nalezn\\w*|payment\\w*|saldo'),
  summarize: rx('podsum\\w*|zestaw\\w*|summary|tracker'),
  order: rx('zamow\\w*|zgodnosc\\w*|zgadza\\w*|order'),
  vendor: rx('dostawc\\w*|vendor\\w*|supplier\\w*'),
  compare: rx('porown\\w*|comparison|compare|evaluation|ocena'),
  tests: rx('test\\w*'),
  integration: rx('integrac\\w*|integrat\\w*|contract testing'),
  postmortem: rx('postmortem|przyczyn\\w* awari\\w*|po awari\\w*|po przywroceniu|po awari\\w*'),
  data: rx('dan(?:e|ych|ymi|ym)|data|rekord\\w*'),
  quality: rx('jakosc\\w*|quality|wadliw\\w*|brakuj\\w*'),
  migration: rx('migrac\\w*|migration'),
  diesel: rx('diesel\\w*|diesla|dieslu|wysokoprezn\\w*'),
  tires: rx('opon\\w*|felg\\w*|kola|kol|tire\\w*|wheel\\w*'),
  fleet: rx('flot\\w*|fleet'),
  market: rx('rynk\\w*|rynek|popyt\\w*|market\\w*'),
  maintenance: rx('przeglad\\w*|konserwac\\w*|maintenance'),
  ev: rx('aut\\w* elektryczn\\w*|samochod\\w* elektryczn\\w*|pojazd\\w* elektryczn\\w*|electric vehicle\\w*|ev'),
  symptoms: rx('objaw\\w*|usterk\\w*|troubleshoot\\w*|diagnos\\w*|diagnoz\\w*|zdiagnoz\\w*|gasnie'),
};
const industries = {
  welding: rx('spaw\\w*|zespaw\\w*|pospaw\\w*|spo[i]?n\\w*|zgrze\\w*|weld\\w*'),
  automotive: rx('samochod\\w*|pojazd\\w*|auto|auta|autem|autu|autach|autami|automotive|vehicle\\w*|car|cars|diesel\\w*|diesla|mechanik samochod\\w*'),
  spa: rx('jacuzzi|saun\\w*|spa|wanna z hydromasaz\\w*|hydromasaz\\w*'),
  locksmith: rx('elektrozaczep\\w*|slusar\\w*|zamek|zamk(?:a|u|iem|i|ow|ach|ami)|wkladk\\w*|locksmith'),
  plumbing: rx('hydraul\\w*|instalac\\w* wodn\\w*|rur\\w*|zlew\\w*|plumbing'),
  electrical: rx('wideodomofon\\w*|domofon\\w*|elektryk\\w*|instalac\\w* elektryczn\\w*|electrical'),
  marine: rx('jacht\\w*|lodz\\w*|lodzi\\w*|marine|zeglar\\w*'),
  roofing: rx('rynien|rynn\\w*|dach\\w*|roof\\w*'),
  hvac: rx('pomp\\w* ciepl\\w*|klimatyzac\\w*|klimatyzator\\w*|chlodni\\w*|hvac'),
  gate: rx('bram\\w*|furtk\\w*|gate\\w*')
};
const industryOf = (s) => Object.keys(industries).filter(k=>industries[k].test(s));
function activeText(query) {
  // Fold accents without losing punctuation used for negation boundaries.
  const text=query.toLocaleLowerCase('pl-PL').replace(/ł/g,'l')
    .normalize('NFD').replace(/[\u0300-\u036f]/g,'');
  return normalise(text.replace(/\b(?:nie chodzi o|nie dotyczy|nie mam na mysli|nie interesuje mnie)\s+.*?(?=[,.;!?\n]|\b(?:ale|lecz|tylko|natomiast)\b|$)/giu,' ')
    .replace(/\b(?:bez|nie ma|nie)\s+(?:seo|gsc|samochod\w*|auta|formularz\w*|bram\w*|furtk\w*)\b/giu,' '));
}
function classify(q) {
  const H=k=>has(q,p[k]);
  let is=industryOf(q);
  if(p.ev.test(q)&&!is.includes('automotive')) is.unshift('automotive');
  if(is.includes('welding')) is=is.filter(i=>i!=='gate');
  if(is.includes('automotive')&&p.ev.test(q)) is=is.filter(i=>i!=='electrical');
  const industry=is[0]??'unknown';
  const finish=(intent,domain='other',reason)=>({intent,domain,industry,reason});
  const seo=H('seo')||(H('sitemap')&&H('web'));
  const form=H('form')&&!rx('krotk\\w* form\\w*|short form|formula sheet').test(q);
  const post=H('postmortem')&&rx('raport|postmortem|przyczyn\\w*').test(q)&&rx('po|postmortem').test(q);
  const itest=H('tests')&&H('integration');
  if(rx('google maps|map\\w* (?:miast\\w*|warszawy|dojazd\\w*|tras\\w*)').test(q)&&!H('sitemap')) return finish('unsupported');
  if(rx('olx|sms|whatsapp|telegram|iphone|wirus\\w*|malware|kasyno').test(q)&&rx('wyslij|wysyl\\w*|zadzwon|przydziel\\w*|znajdz|usun|zablokuj|uruchom').test(q)) return finish('unsupported');
  if(form&&seo&&!H('alt')&&!post&&!itest) return finish('ambiguous');
  if(is.length>1&&!is.every(i=>['welding','gate'].includes(i))) return finish('ambiguous');
  if(post) return finish('postmortem');
  if(itest) return finish('integration-test');
  if(H('invoice')) {
    if(H('summarize')||H('payment')&&!H('order')&&!H('review')) return finish('invoice-summary');
    if(H('review')||H('order')) return finish('invoice-check');
  }
  if(H('data')&&H('migration')) return finish('data-migration');
  if(H('data')&&H('quality')) return finish('data-quality');
  if(H('vendor')&&H('compare')) return finish('vendor-compare');
  if(!seo&&H('competitor')&&H('compare')&&H('market')) return finish('market-research');
  if(seo){
    if(H('sitemap')) return finish('seo-sitemap','seo');
    if(H('redirects')) return finish('seo-redirects','seo');
    if(H('alt')||H('media')) return finish('seo-images','seo');
    if(H('competitor')) return finish('seo-competitor','seo');
    if(H('local')&&H('web')) return finish('seo-local','seo');
    if(H('content')&&rx('optymaliz\\w*|zoptymaliz\\w*|popraw\\w*').test(q)) return finish('seo-content','seo');
    if(H('review')) return finish('seo-audit','seo');
    return finish('seo-general','seo');
  }
  if(industry==='welding') return finish('welding','welding');
  if(H('estimate')||(H('offer')&&H('create')&&H('repair'))){
    if(H('email')&&H('create')) return finish('estimate-email','estimate');
    if(H('review')&&(H('prior')||!H('create'))) return finish('estimate-review','estimate');
    if(H('create')) return finish('estimate-create','estimate');
    return finish('estimate-general','estimate');
  }
  if(form){
    if(H('popup')&&!H('repair')&&rx('popraw\\w*|projekt\\w*|wyskakuj\\w*|popup').test(q)) return finish('form-popup','form');
    if(H('repair')||H('validation')||H('upload')) return finish('form-repair','form');
    if(H('cro')) return finish('form-cro','form');
    return finish('form-general','form');
  }
  if(H('intake')&&H('triage')) return finish('ticket-triage','form');
  if(H('intake')&&H('accept')&&!H('ev')) return finish('service-intake','form');
  if(H('email')&&H('followup')) return finish('email-followup');
  if(H('customer')&&H('reply')) return finish('customer-reply');
  if(industry==='automotive'){
    if(H('fleet')) return finish('fleet');
    if(H('diesel')) return finish('diesel');
    if(H('ev')) return finish('ev');
    if(H('tires')) return finish('tires');
    if(H('maintenance')) return finish('vehicle-maintenance');
    if(H('symptoms')||H('repair')) return finish('vehicle-diagnosis');
  }
  if(industry!=='unknown') return finish('physical-repair');
  return finish('unknown');
}
const by = (s,k)=>p[k].test(s);
const any = (s,...ks)=>ks.some(k=>by(s,k));
const all = (s,...ks)=>ks.every(k=>by(s,k));
// Evidence rules, not catalogue IDs. Primary title/id must describe the
// requested operation; a coincidental word in a description cannot qualify.
function evidence(intent,m,full,item,industry,q){
  const h=k=>by(m,k), a=(...ks)=>any(m,...ks), both=(...ks)=>all(m,...ks);
  const framework=rx('laravel\\w*|next js|react|vue|svelte|django|flask|angular|rails');
  const sameFramework=normalise(item.title+' '+item.id).match(framework)?.[0]?.trim();
  const requestFramework=q.match(framework)?.[0]?.trim();
  const normFramework=x=>x?.replace(/laravel\w*/,'laravel');
  const frameworkMatch=normFramework(requestFramework)===normFramework(sameFramework);
  switch(intent){
    case 'estimate-review': return both('estimate','review')&&!h('email')?12:0;
    case 'estimate-create': return both('estimate','create')&&!h('email')?12:0;
    case 'estimate-email': return both('estimate','email')?12:0;
    case 'estimate-general': return h('estimate')&&!h('email')?8:0;
    case 'welding': return industries.welding.test(m)?12:0;
    case 'form-repair':
      if(!h('form')||rx('short form|krotk\\w* form\\w*|video|film\\w*').test(m)||h('cro')&&!h('validation')) return 0;
      if(sameFramework&&!frameworkMatch) return 0;
      if(h('validation')||by(full,'validation')) return 12+(sameFramework&&frameworkMatch?8:0);
      if(all(full,'intake','crm')&&any(full,'upload','media')) return 8;
      return 0;
    case 'form-cro': return both('form','cro')&&!rx('signup|rejestrac\\w*').test(m)?12:0;
    case 'form-popup': return both('form','popup')?12:0;
    case 'form-general': return h('form')&&!rx('short form|film\\w*|video|formula|formulas').test(m)?8+(by(q,'crm')&&all(full,'intake','crm')?5:0):0;
    case 'service-intake': return h('intake')&&h('accept')&&!rx('role intake|rekrutac\\w*|body paint|blacharsk\\w*|lakiernicz\\w*').test(m)?12:0;
    case 'ticket-triage': return both('intake','triage')?12:0;
    case 'seo-sitemap': return both('seo','sitemap')?12:0;
    case 'seo-redirects': return both('seo','redirects')?12:0;
    case 'seo-images': return h('seo')&&a('media','alt')?12:0;
    case 'seo-competitor': return both('seo','competitor')&&rx('research|analiz\\w*').test(m)?12:0;
    case 'seo-local': return both('seo','local')?12:0;
    case 'seo-content': return both('seo','content')&&h('cro')?12:0;
    case 'seo-audit': return h('seo')&&rx('audyt|audit').test(m)?12:0;
    case 'seo-general': return h('seo')?8:0;
    case 'fleet': return h('fleet')&&industries.automotive.test(m)?12:0;
    case 'market-research': return h('competitor')&&(h('market')||h('compare'))?12+(h('market')?4:0):0;
    case 'diesel': return h('diesel')?12:0;
    case 'ev': return h('ev')?12:0;
    case 'tires': return h('tires')&&industry==='automotive'?12:0;
    case 'vehicle-maintenance': return h('maintenance')&&industries.automotive.test(m)?12:0;
    case 'vehicle-diagnosis': return h('symptoms')&&industries.automotive.test(m)&&!a('diesel','ev','tires','maintenance')?12:0;
    case 'invoice-check': return both('invoice','review')?12:0;
    case 'invoice-summary': return h('invoice')&&a('payment','summarize')?12:0;
    case 'vendor-compare': return both('vendor','compare')?12:0;
    case 'email-followup': return both('email','followup')?12:0;
    case 'customer-reply': return both('customer','reply')&&!h('estimate')&&!rx('faq|pytania i odpowiedzi').test(m)?12:0;
    case 'integration-test': return both('tests','integration')?12:0;
    case 'postmortem': return h('postmortem')?12:0;
    case 'data-quality': return both('data','quality')&&!rx('governance|odpowiedzialnos\\w*').test(m)?12:0;
    case 'data-migration': return both('data','migration')?12:0;
    case 'physical-repair': return industry!=='unknown'&&industries[industry].test(m)&&h('repair')?12:0;
    default: return 0;
  }
}
const stop=new Set('a i o w z ze do na pod od co czy jak go jej jego ten tego to jest przy wraz prosze klient klienta klientow customer client sprawdz sprawdzic napraw naprawa naprawy przygotuj opracuj wykonaj zrob rob teraz dalej wszystko zadanie zadania msw hermes serwis serwisowy serwisowe uslug uslugi usluga zakres koszt dane danych baza bazy dane kontrola sprawdzanie plan ocena analiza projekt tworzenie przygotowanie wyniki'.split(' '));
function meaningful(s){
 return new Set(s.split(' ').filter(x=>x.length>=4&&!stop.has(x)));
}
function rankBonus(q,m,full){
 const qt=meaningful(q), mt=meaningful(m), ft=meaningful(full);
 let score=0;
 for(const t of qt) if(mt.has(t)) score+=2; else if(ft.has(t)) score+=0.5;
 for(const k of Object.keys(p)) if(p[k].test(q)&&p[k].test(m)) score+=1;
 return score;
}
export function routeSkill(query,catalog,options={}){
  const no=(status,domain='other',industry='unknown',intent='unknown',extra={})=>({matched:false,needsReview:true,domain,industry,intent,matches:[],status,...extra});
  if(!options||typeof options!=='object'||Array.isArray(options)) return no('INVALID_INPUT');
  const {limit=5}=options;
  if(typeof query!=='string'||query.length<2||query.length>MAX_QUERY||/\S{129}/u.test(query)||!Array.isArray(catalog)||catalog.length>MAX_SKILLS||!Number.isInteger(limit)||limit<1||limit>20) return no('INVALID_INPUT');
  const q=activeText(query);
  if(!q||!meaningful(q).size&&q.split(' ').every(t=>stop.has(t)||t.length<2)) return no('NO_TERMS');
  const explicit=/^\s*skill\s*:\s*([a-z0-9][a-z0-9_-]*)\s*$/i.exec(query);
  const c=explicit?{domain:'other',industry:'unknown',intent:'explicit-id'}:classify(q);
  const found=[],seen=new Set();
  for(const raw of catalog){
    const item=adaptCatalogRecord(raw);
    if(!item||seen.has(item.identity)) continue;
    seen.add(item.identity);
    if(explicit&&item.slug!==normalise(explicit[1]).replaceAll(' ','-')) continue;
    const m=normalise([item.id,item.title,item.domain].join(' '));
    const full=normalise([m,item.description].join(' '));
    const specific=industryOf(normalise([full,item.repo].join(' ')));
    // A broad repository may mention a domain in its name. For automotive,
    // the actual catalogue has a whole repo devoted solely to that industry.
    // Avoid generic gate/lock words in software ("gatekeeper", "lock") as provenance.
    const sector=specific.filter(i=>i!=='gate');
    if(!explicit&&sector.some(i=>i!==c.industry)&&!(c.industry==='welding'&&sector.every(i=>i==='welding'))&&
      !(c.industry==='unknown'&&sector.length===0)) continue;
    let base=explicit?(item.slug===normalise(explicit[1]).replaceAll(' ','-')?100:0):evidence(c.intent,m,full,item,c.industry,q);
    // For ordinary unclassified queries, permit a precise name or at least
    // three substantive shared title tokens; never key off repo or generic words.
    if(!explicit&&c.intent==='unknown'&&c.industry==='unknown'){
      const queryTerms=meaningful(q), mt=meaningful(m);
      const overlap=[...queryTerms].filter(x=>mt.has(x)).length;
      if(!/\b(?:nie|bez)\b/.test(q)&&queryTerms.size>=3&&overlap>=3&&overlap/queryTerms.size>=0.65) base=6;
    }
    if(!base) continue;
    let score=base+rankBonus(q,m,full);
    if(c.industry!=='unknown'&&sector.includes(c.industry)) score+=6;
    const {id,slug,title,repo,sha,path,license,pinned}=item;
    found.push({id,slug,title,repo,sha,path,license,pinned,score,reviewRequired:true,actionsExecuted:false});
  }
  found.sort((a,b)=>b.score-a.score||a.id.localeCompare(b.id,'pl')||a.repo.localeCompare(b.repo)||a.path.localeCompare(b.path)||a.sha.localeCompare(b.sha));
  const names=new Set();
  const matches=found.filter(i=>{if(names.has(i.slug))return false;names.add(i.slug);return true}).slice(0,limit).map(({slug,...i})=>i);
  const hint=!matches.length&&c.intent==='estimate-review'?'LOCAL_ESTIMATE_REVIEW_GUIDANCE':!matches.length&&c.intent==='welding'&&industries.gate.test(q)?'LOCAL_WELDING_GUIDANCE_REVIEW':null;
  const extra=hint?{fallbackHint:{kind:hint,exactMatch:false,reviewRequired:true,actionsExecuted:false}}:{};
  return matches.length?{matched:true,needsReview:true,domain:c.domain,industry:c.industry,intent:c.intent,matches,status:'CANDIDATES_ONLY'}:no('NO_MATCH',c.domain,c.industry,c.intent,extra);
}
