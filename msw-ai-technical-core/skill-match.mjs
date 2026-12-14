/**
 * MSW skill discovery: local, deterministic text-only matching.
 * No network, external execution, logging, credentials or customer persistence.
 * This is a candidate adapter; Hermes production integration is NOT implied.
 */
const MAX_QUERY = 500;
const MAX_SKILLS = 20000;
const MAX_FIELD = 1500;

export function normalise(value) {
  if (typeof value !== 'string') return '';
  return value.toLocaleLowerCase('pl-PL')
    .replace(/[łŁ]/g, 'l')
    .normalize('NFD').replace(/[\u0300-\u036f]/g, '')
    .replace(/[^a-z0-9]+/g, ' ').trim().replace(/\s+/g, ' ');
}

const WORDS = new Map(Object.entries({
  kosztorys: 'estimate', kosztorysu: 'estimate', kosztorysy: 'estimate',
  wycena: 'estimate', wyceny: 'estimate', wycen: 'estimate',
  quote: 'estimate', quotes: 'estimate', quotation: 'estimate', estimate: 'estimate', estimates: 'estimate',
  zakres: 'scope', zakresu: 'scope', scope: 'scope',
  naprawa: 'repair', naprawy: 'repair', naprawe: 'repair', napraw: 'repair', repair: 'repair',
  klient: 'client', klienta: 'client', customer: 'client', client: 'client',
  formularz: 'form', formularza: 'form', formularzy: 'form', form: 'form', forms: 'form',
  zdjecia: 'photo', zdjecie: 'photo', zdjec: 'photo', zdjeciami: 'photo',
  images: 'photo', image: 'photo', photo: 'photo', photos: 'photo',
  upload: 'upload', przesylanie: 'upload', zalacznik: 'upload',
  baza: 'crm', bazie: 'crm', bazy: 'crm', crm: 'crm', przekazaniem: 'intake',
  zgloszenie: 'intake', zgloszenia: 'intake', intake: 'intake',
  spawacz: 'welding', spawanie: 'welding', spawalnicza: 'welding',
  spawalniczy: 'welding', welding: 'welding', weld: 'welding',
  spaw: 'welding', spawu: 'welding', spawy: 'welding', spawow: 'welding',
  spoina: 'welding', spoiny: 'welding', spoinie: 'welding', spawania: 'welding',
  brama: 'gate', bramy: 'gate', bram: 'gate', bramie: 'gate', brame: 'gate', gate: 'gate', gates: 'gate',
  furtka: 'gate', furtki: 'gate', furtke: 'gate', furtce: 'gate',
  auto: 'automotive', auta: 'automotive', samochod: 'automotive',
  samochodu: 'automotive', samochodowy: 'automotive', samochodowa: 'automotive',
  automotive: 'automotive', vehicle: 'automotive', car: 'automotive',
  mapa: 'sitemap', mapy: 'sitemap', witryny: 'site', witryna: 'site', sitemap: 'sitemap',
  indeksacja: 'indexing', indeksowania: 'indexing', indeksowanie: 'indexing', indexing: 'indexing',
  seo: 'seo', gsc: 'gsc', search: 'search', console: 'console', google: 'google',
  audyt: 'audit', audit: 'audit', ranking: 'rank',
  mail: 'email', email: 'email', wiadomosc: 'email', wiadomosci: 'email',
  walidacja: 'validation', validation: 'validation', handling: 'handling',
  bledow: 'error', bledy: 'error', error: 'error', errors: 'error'
}));
const STOP = new Set('i a do z ze w na pod dla oraz ze sie by u od co czy jak go jej jego ten tego to jest przy wraz sprawdz przyslal prosze klientka'.split(' '));

function tokens(text) {
  const out = new Set();
  const normalized = normalise(text);
  const siteContext = /\b(?:witryna|witryny|witryn|witryne|strona|strony|stron|seo|gsc|sitemap|indexing|indeksowanie|google|console)\b/.test(normalized);
  for (const word of normalized.split(' ')) {
    if (word.length < 2 || STOP.has(word)) continue;
    // A generic map is not a sitemap. Require website/search context for PL map words.
    if ((word === 'mapa' || word === 'mapy') && !siteContext) { out.add('map'); continue; }
    out.add(WORDS.get(word) || word);
  }
  return out;
}

const PROFILES = Object.freeze({
  estimate: new Set(['estimate', 'scope', 'repair']),
  form: new Set(['form', 'intake', 'photo', 'upload', 'crm']),
  welding: new Set(['welding', 'gate']),
  seo: new Set(['sitemap', 'gsc', 'seo', 'indexing', 'google', 'console'])
});
function profile(set) {
  // Prefer specific domain cues over generic verbs like "napraw".
  if (set.has('welding')) return 'welding';
  if (set.has('form') || set.has('intake')) return 'form';
  if (set.has('sitemap') || set.has('gsc')) return 'seo';
  if (set.has('estimate') || set.has('scope')) return 'estimate';
  const counts = Object.entries(PROFILES).map(([name, keys]) => [name, name === 'welding' && !set.has('welding') ? 0 : [...keys].filter(v => set.has(v)).length]);
  counts.sort((a, b) => b[1] - a[1]);
  return counts[0][1] > 0 ? counts[0][0] : 'other';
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

/**
 * Anonymised query + source catalogue -> candidates. No execution/approval.
 * @param {string} query
 * @param {Array<{id?:string,slug?:string,title?:string,description?:string,domain?:string,repo?:string,sha?:string}>} catalog
 * @param {{limit?:number}} options
 */
export function routeSkill(query, catalog, {limit = 5} = {}) {
  if (typeof query !== 'string' || query.length < 2 || query.length > MAX_QUERY ||
      !Array.isArray(catalog) || catalog.length > MAX_SKILLS ||
      !Number.isInteger(limit) || limit < 1 || limit > 20) {
    return {matched:false,needsReview:true,domain:'other',matches:[],status:'INVALID_INPUT'};
  }
  // Query tokens can contain customer identifiers; keep them local and never return them.
  const q = tokens(query), scope = profile(q);
  // Explicit estimate review is distinct from preparing a new quote even
  // without "otrzymany". A creation imperative wins only without an
  // existing-document cue. Ambiguous results remain advisory.
  const normalizedQuery = normalise(query);
  const reviewCue = /\b(?:sprawdz|zweryfikuj|przejrzyj|skontroluj|ocen|review|verify|audit|check)\b/.test(normalizedQuery);
  const existingCue = /\b(?:przyslal|przyslala|przeslal|przeslala|otrzymalem|otrzymalam|otrzymalismy|otrzymany|gotowy|istniejacy|received|existing|submitted)\b/.test(normalizedQuery);
  const creationCue = /\b(?:przygotuj|stworz|opracuj|wygeneruj|wylicz|oblicz|create|generate|draft|prepare)\b/.test(normalizedQuery);
  const existingEstimateReview = scope === 'estimate' && q.has('estimate') &&
    reviewCue && (existingCue || !creationCue);
  if (!q.size) return {matched:false,needsReview:true,domain:scope,matches:[],status:'NO_TERMS'};
  const found = [], seen = new Set();
  for (const raw of catalog) {
    const item = adaptCatalogRecord(raw);
    if (!item || seen.has(item.identity)) continue;
    seen.add(item.identity);
    const {id, slug, title, description, domain, repo, sha, path, license, pinned} = item;
    const t = tokens([id, title, description, domain, repo].join(' '));
    // Do not fill a specialist gap with unrelated estimates or car procedures.
    if (scope === 'welding' && !t.has('welding')) continue;
    if (scope === 'estimate' && !q.has('automotive') && t.has('automotive')) continue;
    if (scope === 'estimate' && !q.has('email') && t.has('email')) continue;
    // For an already-received estimate, a quote-drafting workflow can be
    // inappropriate even if its generic metadata scores highly.
    if (existingEstimateReview) {
      const intent = normalise([id, title].join(' '));
      const reviewEvidence = /\b(?:review|reviewer|audit|auditor|verify|verification|validate|validation|check|checker|kontrola|kontrolowanie|weryfikacja|sprawdzanie|ocena|analiza)\b/.test(intent);
      const draftOnly = /\b(?:drafter|draft|drafting|generator|generate|tworzenie|opracowanie|generowanie|przygotowanie)\b/.test(intent) && !reviewEvidence;
      if (!reviewEvidence || draftOnly) continue;
    }
    // Explicit intent requires a domain signal, not only a shared generic word.
    if (scope === 'estimate' && q.has('estimate') && !t.has('estimate')) continue;
    if (scope === 'form' && q.has('form') && !t.has('form')) continue;
    if (scope === 'form' && !q.has('automotive') && t.has('automotive')) continue;
    if (scope === 'form' && q.has('form') && q.has('repair') &&
        !['handling','validation','error','photo','upload','crm','intake'].some(term => t.has(term))) continue;
    if (scope === 'seo' && q.has('sitemap') && (!t.has('sitemap') ||
        !['seo','gsc','indexing','google','console'].some(term => t.has(term)))) continue;
    let score = 0;
    for (const token of q) if (t.has(token)) score += ['estimate','sitemap','welding','form','intake','scope'].includes(token) ? 4 : 2;
    if (scope === 'estimate' && t.has('estimate') && t.has('scope')) score += 3;
    // Estimate review is more specific than buyer discovery: a generic client + quote
    // match must not outrank a candidate whose title/id describes quote preparation or review.
    if (scope === 'estimate' && (q.has('scope') || q.has('repair')) && t.has('estimate') &&
        ['scope','repair','proposal','drafter','reviewer'].some(term => t.has(term))) score += 4;
    if (scope === 'form' && t.has('form') && (t.has('intake') || t.has('crm'))) score += 3;
    if (scope === 'form' && q.has('repair') && t.has('form')) {
      if (t.has('handling') || t.has('validation') || t.has('error')) score += 8;
      if (t.has('cro') && !q.has('cro')) score -= 5;
      if (t.has('laravel') && !q.has('laravel')) score -= 3;
    }
    if (scope === 'seo' && t.has('sitemap') && (t.has('seo') || t.has('gsc'))) score += 4;
    if (scope === 'welding' && t.has('welding') && (t.has('estimate') || t.has('gate'))) score += 6;
    if (scope === 'welding' && t.has('automotive') && !t.has('welding')) score -= 15;
    if (scope === 'estimate' && !q.has('automotive') && t.has('automotive')) score -= 6;
    if (scope === 'form' && !t.has('form') && !t.has('intake') && !t.has('crm')) score -= 8;
    if (scope === 'seo' && !t.has('sitemap') && !t.has('seo') && !t.has('gsc')) score -= 8;
    if (scope === 'estimate' && q.has('automotive') && t.has('automotive')) score += 6;
    if (score >= 4) {
      found.push({id,title,repo,sha,path,license,pinned,score,slug,
        reviewRequired:true,actionsExecuted:false});
    }
  }
  found.sort((a,b) => b.score-a.score || a.id.localeCompare(b.id,'pl'));
  // Collapse same-name candidates only in the result view, not in source identity.
  const names = new Set();
  const matches = found.filter(item => {
    if (names.has(item.slug)) return false;
    names.add(item.slug); return true;
  }).slice(0,limit).map(({slug, ...item}) => item);
  // A local reference hint is advisory only. It never names an executable tool,
  // changes NO_MATCH into a match, or authorizes a fallback call.
  const fallbackHint = !matches.length && existingEstimateReview
    ? {kind:'LOCAL_ESTIMATE_REVIEW_GUIDANCE',exactMatch:false,reviewRequired:true,actionsExecuted:false}
    : !matches.length && scope === 'welding' && q.has('welding') && q.has('gate')
      ? {kind:'LOCAL_WELDING_GUIDANCE_REVIEW',exactMatch:false,reviewRequired:true,actionsExecuted:false} : null;
  return {matched:matches.length>0,needsReview:true,domain:scope,matches,
    ...(fallbackHint ? {fallbackHint} : {}),status:matches.length?'CANDIDATES_ONLY':'NO_MATCH'};
}
