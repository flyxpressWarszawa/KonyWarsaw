import {test} from 'node:test';
import assert from 'node:assert/strict';
import {normalise, routeSkill} from '../skill-match.mjs';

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
test('generic quote review does not incorrectly choose car domain', () => {
  const r=routeSkill('Klient przysłał kosztorys, sprawdź zakres naprawy', skills);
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
