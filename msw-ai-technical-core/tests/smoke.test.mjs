import test from 'node:test';import assert from 'node:assert/strict';
process.env.PORT='18997';
const m=await import('../server.mjs');
const base='http://127.0.0.1:18997';
const read=async p=>{const r=await fetch(base+p);return [r.status,await r.json()]};
test('catalogue cardinalities and disabled physical controls',()=>{assert.equal(m.families.length,40);assert.equal(m.spec.length,1000);assert.equal(m.agents.length,1000);assert.equal(m.lessons.length,1200);assert.equal(m.labs.length,1600);assert.equal(m.agents.filter(x=>x.online||x.autonomous_device_control).length,0)});
test('status contract is explicit on lack of QPU and training',async()=>{const [c,s]=await read('/api/status');assert.equal(c,200);assert.equal(s.hardware_qpu_connected,false);assert.equal(s.model_training,false);assert.equal(s.counts.labs,1600)});
test('pagination bounded and filter',async()=>{const [c,d]=await read('/api/specializations?group=POJAZDY&per_page=500');assert.equal(c,200);assert.equal(d.items.length,50);assert(d.items.every(x=>x.group==='POJAZDY'))});
test('lesson deep detail',async()=>{const [c,d]=await read('/api/curriculum/item?id=L-smart-home-01-01');assert.equal(c,200);assert(d.item.content.procedura.length===6);assert(d.source.startsWith('https:'))});
test('Bell exact state and no hardware',async()=>{const [c,d]=await read('/api/quantum/bell');assert.equal(c,200);assert.equal(d.probabilities['00'],0.5);assert.equal(d.remote_qpu_executed,false)});
test('unconfigured message route refuses to pretend delivery',async()=>{const r=await fetch(base+'/api/peer/message',{method:'POST'});assert.equal(r.status,503)});
test('refresh route requires server secret',async()=>{const r=await fetch(base+'/api/internal/refresh',{method:'POST'});assert.equal(r.status,403)});
test('unknown path responds 404',async()=>{const [c]=await read('/api/no-such-path');assert.equal(c,404)});

/* This suite is explicitly invoked by the existing immutable CI baseline.
 * Synthetic metadata only; no external instructions, tools or customer data. */
test('Hermes candidate router: four owner acceptance prompts stay read-only',async()=>{
  const {routeSkill}=await import('../skill-match.mjs');
  const catalogue=[
    {name:'quote-drafter',title:'Opracowanie oferty i kosztorysu'},
    {name:'repair-estimate-reviewer',title:'Kontrola kosztorysu naprawy samochodu',repo:'example/automotive-skills'},
    {name:'form-upload-validation',title:'Walidacja formularza ze zdjęciami i przekazaniem do CRM'},
    {name:'seo-sitemap-check',title:'Google Search Console: kontrola mapy witryny'}
  ];
  const cases=[
    ['klient przysłał kosztorys, sprawdź zakres naprawy','estimate',null,'LOCAL_ESTIMATE_REVIEW_GUIDANCE'],
    ['napraw formularz ze zdjęciami i przekazaniem do bazy','form','form-upload-validation',null],
    ['mobilny spawacz wycena naprawy bramy','welding',null,'LOCAL_WELDING_GUIDANCE_REVIEW'],
    ['Google Search Console mapa witryny','seo','seo-sitemap-check',null]
  ];
  for (const [query,domain,expected,hint] of cases){
    const result=routeSkill(query,catalogue);
    assert.equal(result.domain,domain,query);
    assert.equal(result.needsReview,true,query);
    assert.equal(result.matches[0]?.id??null,expected,query);
    assert.equal(result.fallbackHint?.kind??null,hint,query);
    assert.equal(result.status,expected?'CANDIDATES_ONLY':'NO_MATCH',query);
    if(hint) assert.equal(result.fallbackHint.actionsExecuted,false,query);
    assert(result.matches.every(x=>x.reviewRequired===true&&x.actionsExecuted===false),query);
  }
});
test('cleanup',()=>{m.server.close()});

test('Hermes plain estimate review imperatives do not substitute drafting',async()=>{
  const {routeSkill}=await import('../skill-match.mjs');
  const draft={name:'quote-drafter',title:'Opracowanie oferty i kosztorysu'};
  const review={name:'technical-estimate-reviewer',title:'Weryfikacja kosztorysu i zakresu naprawy'};
  for(const query of ['Skontroluj kosztorys klienta','Sprawdź kosztorys','Oceń kosztorys klienta','Review customer estimate']){
    const r=routeSkill(query,[draft]);
    assert.equal(r.status,'NO_MATCH',query);
    assert.equal(r.fallbackHint.kind,'LOCAL_ESTIMATE_REVIEW_GUIDANCE',query);
    assert.equal(r.fallbackHint.actionsExecuted,false,query);
  }
  const r=routeSkill('Skontroluj kosztorys klienta',[draft,review]);
  assert.equal(r.matches[0].id,review.name);
  assert.equal(r.matches[0].actionsExecuted,false);
  const c=routeSkill('Przygotuj kosztorys i sprawdź zakres naprawy',[draft]);
  assert.equal(c.matches[0].id,draft.name);
  assert.equal(c.fallbackHint,undefined);
});

test('Hermes advisory responses never echo arbitrary query tokens',async()=>{
  const {routeSkill}=await import('../skill-match.mjs');
  const catalogue=[{name:'form-upload-validation',title:'Walidacja formularza ze zdjęciami i przekazaniem do CRM'}];
  const marker='syntheticprivateidentifier';
  for(const query of ['napraw formularz '+marker,marker,'i a','x'.repeat(501)]){
    const result=routeSkill(query,catalogue);
    assert.equal(Object.hasOwn(result,'queryTerms'),false);
    assert.equal(JSON.stringify(result).includes(marker),false);
    assert.equal(JSON.stringify(result).includes(query),false);
    assert.equal(result.needsReview,true);
  }
});
