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
  brama: 'gate', bramy: 'gate', bram: 'gate', gate: 'gate', gates: 'gate',
  auto: 'automotive', auta: 'automotive', samochod: 'automotive',
  samochodu: 'automotive', samochodowy: 'automotive', samochodowa: 'automotive',
  automotive: 'automotive', vehicle: 'automotive', car: 'automotive',
  mapa: 'sitemap', mapy: 'sitemap', witryny: 'site', witryna: 'site', sitemap: 'sitemap',
  indeksacja: 'indexing', indeksowania: 'indexing', indeksowanie: 'indexing', indexing: 'indexing',
  seo: 'seo', gsc: 'gsc', search: 'search', console: 'console', google: 'google',
  audyt: 'audit', audit: 'audit', ranking: 'rank'
}));
const STOP = new Set('i a do z ze w na pod dla oraz ze sie by u od co czy jak go jej jego ten tego to jest przy wraz sprawdz przyslal prosze klientka'.split(' '));

function tokens(text) {
  const out = new Set();
  for (const word of normalise(text).split(' ')) {
    if (word.length < 2 || STOP.has(word)) continue;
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
  const counts = Object.entries(PROFILES).map(([name, keys]) => [name, [...keys].filter(v => set.has(v)).length]);
  counts.sort((a, b) => b[1] - a[1]);
  return counts[0][1] > 0 ? counts[0][0] : 'other';
}

function safeText(value) {
  return typeof value === 'string' && value.length <= MAX_FIELD ? value : '';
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
    return {matched:false,needsReview:true,domain:'other',queryTerms:[],matches:[],status:'INVALID_INPUT'};
  }
  const q = tokens(query), scope = profile(q);
  if (!q.size) return {matched:false,needsReview:true,domain:scope,queryTerms:[],matches:[],status:'NO_TERMS'};
  const found = [], seen = new Set();
  for (const raw of catalog) {
    if (raw === null || typeof raw !== 'object') continue;
    const id = safeText(raw.id || raw.slug), slug = normalise(id).replaceAll(' ', '-');
    if (!slug || seen.has(slug)) continue;
    seen.add(slug);
    const title = safeText(raw.title);
    const desc = safeText(raw.description);
    const domain = normalise(safeText(raw.domain));
    const t = tokens([id, title, desc, domain].join(' '));
    let score = 0;
    for (const token of q) if (t.has(token)) score += ['estimate','sitemap','welding','form','intake','scope'].includes(token) ? 4 : 2;
    if (scope === 'estimate' && t.has('estimate') && t.has('scope')) score += 3;
    if (scope === 'form' && t.has('form') && (t.has('intake') || t.has('crm'))) score += 3;
    if (scope === 'seo' && t.has('sitemap') && (t.has('seo') || t.has('gsc'))) score += 4;
    if (scope === 'welding' && t.has('welding') && (t.has('estimate') || t.has('gate'))) score += 6;
    if (scope === 'welding' && t.has('automotive') && !t.has('welding')) score -= 15;
    if (scope === 'estimate' && !q.has('automotive') && t.has('automotive')) score -= 6;
    if (scope === 'form' && !t.has('form') && !t.has('intake') && !t.has('crm')) score -= 8;
    if (scope === 'seo' && !t.has('sitemap') && !t.has('seo') && !t.has('gsc')) score -= 8;
    if (scope === 'estimate' && q.has('automotive') && t.has('automotive')) score += 6;
    if (score >= 4) {
      found.push({id,title,repo:safeText(raw.repo),sha:safeText(raw.sha),score,
        reviewRequired:true,actionsExecuted:false});
    }
  }
  found.sort((a,b) => b.score-a.score || a.id.localeCompare(b.id,'pl'));
  const matches = found.slice(0,limit);
  return {matched:matches.length>0,needsReview:true,domain:scope,queryTerms:[...q],matches,
    status:matches.length?'CANDIDATES_ONLY':'NO_MATCH'};
}
