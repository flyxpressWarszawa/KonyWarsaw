import {test} from 'node:test';
import assert from 'node:assert/strict';
import {normalise, routeSkill, adaptCatalogRecord} from '../skill-match.mjs';

const skills = [
  {id:'repair-estimate-reviewer',title:'Review automotive repair estimates',description:'Vehicle car repairs scope diagnostic estimates and quote',domain:'automotive',repo:'shoka-jp/automotive-ai-skills',sha:'90ec36d0'},
  {id:'proposal-and-quote-drafter',title:'Draft a repair quote',description:'Check estimates, parts labor and scope of repair for client',domain:'business'},
  {id:'service-intake',title:'Service intake form',description:'Accept customer photos via upload form and route requests into CRM',domain:'service'},
  {id:'form-cro',title:'Improve form conversions',description:'Review service form and upload experience',domain:'marketing'},
  {id:'welding-quote',title:'Field welding quote for gates',description:'Welding gate repair estimate with scope and customer approval',domain:'welding'},
  {id:'sitemap-seo-audit',title:'Google Search Console sitemap audit',description:'Check sitemap indexing and SEO',domain:'seo'}
];

test('Polish diacritics and token normalisation are stable', () => {
  assert.equal(normalise('Żółć: Łaźnia, Wycena!'), 'zolc laznia wycena');
});
test('generic quote preparation does not incorrectly choose car domain', () => {
  const r=routeSkill('Opracuj kosztorys i zakres naprawy dla klienta', skills);
  assert.equal(r.domain,'estimate');
  assert.equal(r.matched,true);
  assert.equal(r.matches[0].id,'proposal-and-quote-drafter');
  assert.equal(r.matches[0].actionsExecuted,false);
});
test('automotive context selects automotive reviewer', () => {
  const r=routeSkill('Sprawdź kosztorys naprawy samochodu', skills);
  assert.equal(r.matches[0].id,'repair-estimate-reviewer');
});
test('form with photos and CRM routes to intake', () => {
  const r=routeSkill('Napraw formularz ze zdjęciami i przekazaniem do bazy', skills);
  assert.equal(r.matches[0].id,'service-intake');
});
test('welding gate does not choose automotive procedure', () => {
  const r=routeSkill('Mobilny spawacz wycena naprawy bramy', skills);
  assert.equal(r.domain,'welding');
  assert.equal(r.matches[0].id,'welding-quote');
});
test('GSC sitemap routes to sitemap check', () => {
  const r=routeSkill('Google Search Console mapa witryny', skills);
  assert.equal(r.domain,'seo');
  assert.equal(r.matches[0].id,'sitemap-seo-audit');
});
test('unknown description returns no match and cannot execute skills', () => {
  const r=routeSkill('układ gwiazd odległość', skills);
  assert.equal(r.matched,false);
  assert.equal(r.status,'NO_MATCH');
});
test('rejects invalid and oversized inputs without throwing', () => {
  assert.equal(routeSkill('x'.repeat(501),skills).status,'INVALID_INPUT');
  assert.equal(routeSkill('test',[]).status,'NO_MATCH');
  assert.equal(routeSkill('test',skills,{limit:0}).status,'INVALID_INPUT');
});
test('duplicates by slug do not appear in results', () => {
  const s = [skills[3], structuredClone(skills[3])];
  assert.equal(routeSkill('formularz form',s).matches.length,1);
});

const sha='a'.repeat(40);
const pinnedRow={name:'form-handling',title:'Walidacja formularza',repo:'example/skills',license:'MIT',url:`https://github.com/example/skills/blob/${sha}/skills/form/SKILL.md`};
test('accepts name-based catalogue rows and retains pinned source', () => {
  const row=adaptCatalogRecord(pinnedRow);
  assert.equal(row.id,'form-handling');
  assert.equal(row.sha,sha);
  assert.equal(row.path,'skills/form/SKILL.md');
  assert.equal(row.license,'MIT');
  assert.equal(row.pinned,true);
  const r=routeSkill('napraw formularz ze zdjęciami i przekazaniem do bazy',[pinnedRow]);
  assert.equal(r.matches[0].id,'form-handling');
  assert.equal(r.matches[0].reviewRequired,true);
});
test('rejects unsafe, unpinned and mismatched source URLs', () => {
  for(const url of ['https://evil.example/x','https://github.com/example/skills/blob/main/skills/form/SKILL.md',pinnedRow.url+'?x=1']) assert.equal(adaptCatalogRecord({...pinnedRow,url}),null);
  assert.equal(adaptCatalogRecord({...pinnedRow,repo:'other/skills'}),null);
});
test('missing welding evidence yields no match instead of generic quote', () => {
  assert.equal(routeSkill('Mobilny spawacz wycena naprawy bramy',skills.filter(s=>s.id!=='welding-quote')).status,'NO_MATCH');
});
test('same name with distinct provenance is retained for comparison, then collapsed in result', () => {
  const a={...pinnedRow}, b={...pinnedRow,repo:'example/other',url:pinnedRow.url.replace('example/skills','example/other'),title:'Formularz zgłoszenia i baza CRM'};
  assert.notEqual(adaptCatalogRecord(a).identity,adaptCatalogRecord(b).identity);
  const r=routeSkill('formularz przekazaniem do bazy',[a,b]);
  assert.equal(r.matches.length,1);
  assert.equal(r.matches[0].repo,'example/other');
});
test('repository automotive context is not silently selected for a generic estimate', () => {
  const generic={name:'quote-drafter',title:'Opracowanie kosztorysu'};
  const auto={name:'repair-estimate-reviewer',title:'Kontrola kosztorysu naprawy i zakresu zgody klienta',repo:'example/automotive-skills'};
  const r=routeSkill('opracuj kosztorys i zakres naprawy dla klienta',[generic,auto]);
  assert.equal(r.matches[0].id,'quote-drafter');
  assert.equal(r.matches.some(x=>x.id===auto.name),false);
});
test('estimate preparation does not choose an email drafting skill without email intent', () => {
  const r=routeSkill('opracuj kosztorys i zakres naprawy dla klienta',[
    {name:'quote-email',title:'Projekt wiadomości z wyceną dla klienta'},
    {name:'proposal-and-quote-drafter',title:'Opracowanie oferty i kosztorysu z notatek'}]);
  assert.equal(r.matches[0].id,'proposal-and-quote-drafter');
});
test('form repair prioritises validation and error handling over conversion', () => {
  const r=routeSkill('napraw formularz ze zdjęciami i przekazaniem do bazy',[
    {name:'form-cro',title:'Optymalizacja formularza zgłoszenia serwisowego'},
    {name:'form-handling',title:'Walidacja formularza, obsługa błędów i zachowanie wpisanych danych'}]);
  assert.equal(r.matches[0].id,'form-handling');
});

test('scope preparation outranks generic buyer discovery in name/title-only rows', () => {
  // Synthetic metadata-only regression: no private catalogue contents or customer data.
  const r = routeSkill('opracuj kosztorys i zakres naprawy dla klienta', [
    {name:'buyer-discovery-canvas',title:'Rozpoznanie celu klienta przed wyceną'},
    {name:'proposal-and-quote-drafter',title:'Opracowanie oferty i kosztorysu'},
    {name:'repair-estimate-reviewer',title:'Kontrola kosztorysu naprawy i zakresu zgody klienta',repo:'example/automotive-skills'},
    {name:'quote-email',title:'Projekt wiadomości z wyceną dla klienta'}
  ]);
  assert.equal(r.domain,'estimate');
  assert.equal(r.matches[0].id,'proposal-and-quote-drafter');
  assert.equal(r.matches[0].reviewRequired,true);
  assert.equal(r.matches[0].actionsExecuted,false);
  assert.equal(r.matches.some(x => ['repair-estimate-reviewer','quote-email'].includes(x.id)),false);
});


test('technical domain guards reject misleading metadata-only overlap', () => {
  const unrelated = [
    {name:'short-form-clipper',title:'Short form video clips'},
    {name:'role-intake',title:'Define scope before recruitment'},
    {name:'customer-journey-map',title:'Mapa doświadczeń klienta'},
    {name:'body-paint-assistant',title:'Repair automotive body paint',repo:'example/automotive-skills'}
  ];
  assert.equal(routeSkill('napraw formularz ze zdjęciami i przekazaniem do bazy',unrelated).status,'NO_MATCH');
  assert.equal(routeSkill('opracuj kosztorys i zakres naprawy dla klienta',unrelated).status,'NO_MATCH');
  assert.equal(routeSkill('Google Search Console mapa witryny',unrelated).status,'NO_MATCH');
});

test('generic map is not confused with sitemap intent', () => {
  assert.equal(routeSkill('mapa miasta',skills).status,'NO_MATCH');
});

test('general form validation outranks an unspecified framework', () => {
  const items = [
    {name:'framework-form-requests',title:'Walidacja formularzy i żądań w Laravel'},
    {name:'general-form-handling',title:'Walidacja formularza, obsługa błędów'}
  ];
  assert.equal(routeSkill('napraw formularz ze zdjęciami i przekazaniem do bazy',items).matches[0].id,'general-form-handling');
  assert.equal(routeSkill('napraw formularz Laravel',items).matches[0].id,'framework-form-requests');
});

test('weld noun forms use advisory local guidance only for a specialist gap', () => {
  const withoutWelding = skills.filter(s=>s.id!=='welding-quote');
  const r = routeSkill('naprawa spawu bramy',withoutWelding);
  assert.equal(r.domain,'welding');
  assert.equal(r.status,'NO_MATCH');
  assert.equal(r.matched,false);
  assert.equal(r.fallbackHint.kind,'LOCAL_WELDING_GUIDANCE_REVIEW');
  assert.equal(r.fallbackHint.exactMatch,false);
  assert.equal(r.fallbackHint.reviewRequired,true);
  assert.equal(r.fallbackHint.actionsExecuted,false);
});

test('gate alone does not grant a welding fallback or select a welding procedure', () => {
  const r = routeSkill('naprawa bramy',[]);
  assert.equal(r.fallbackHint,undefined);
  assert.notEqual(r.domain,'welding');
});

test('a real specialist candidate suppresses the fallback hint', () => {
  const r = routeSkill('mobilny spawacz wycena naprawy bramy',skills);
  assert.equal(r.matches[0].id,'welding-quote');
  assert.equal(r.fallbackHint,undefined);
});


test('a submitted quote review never substitutes a draft-only procedure', () => {
  const r = routeSkill('klient przysłał kosztorys, sprawdź zakres naprawy',[
    {name:'quote-drafter',title:'Opracowanie oferty i kosztorysu'},
    {name:'buyer-discovery',title:'Rozpoznanie celu klienta przed wyceną'},
    {name:'repair-estimate-reviewer',title:'Kontrola kosztorysu naprawy samochodu',repo:'example/automotive-skills'}
  ]);
  assert.equal(r.domain,'estimate');
  assert.equal(r.status,'NO_MATCH');
  assert.equal(r.matched,false);
  assert.deepEqual(r.fallbackHint,{kind:'LOCAL_ESTIMATE_REVIEW_GUIDANCE',exactMatch:false,reviewRequired:true,actionsExecuted:false});
});

test('a submitted quote review selects an actual domain-appropriate reviewer', () => {
  const r = routeSkill('otrzymałem kosztorys, zweryfikuj zakres naprawy',[
    {name:'quote-drafter',title:'Opracowanie oferty i kosztorysu'},
    {name:'technical-estimate-reviewer',title:'Weryfikacja kosztorysu i zakresu naprawy'}
  ]);
  assert.equal(r.matches[0].id,'technical-estimate-reviewer');
  assert.equal(r.fallbackHint,undefined);
  assert.equal(r.matches[0].actionsExecuted,false);
});

test('creating a quote still allows a drafting candidate', () => {
  const r=routeSkill('opracuj kosztorys i zakres naprawy',[{name:'quote-drafter',title:'Opracowanie oferty i kosztorysu'}]);
  assert.equal(r.matches[0].id,'quote-drafter');
  assert.equal(r.fallbackHint,undefined);
});
