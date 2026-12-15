import {test} from 'node:test';
import assert from 'node:assert/strict';
import {routeSkill,adaptCatalogRecord} from '../skill-match.mjs';
// Synthetic fictional metadata. No registry export, personal details, or actual instructions.
const fixtures=[
 ['quote-drafter','Opracowanie kosztorysu i oferty z notatek'],
 ['estimate-reviewer-auto','Kontrola kosztorysu naprawy samochodu','sample/automotive-skills'],
 ['quote-email','Projekt wiadomości z wyceną dla klienta'],
 ['form-handling','Walidacja formularza, obsługa błędów i zachowanie danych'],
 ['form-requests','Walidacja formularzy w Laravel'],
 ['form-cro','Optymalizacja konwersji formularza zgłoszeniowego'],
 ['popup-cro','Projekt wyskakujących formularzy i pasków kontaktu'],
 ['service-intake-auto','Przyjmowanie zgłoszenia i przekazanie technikowi','sample/automotive-skills'],
 ['ticket-triage','Klasyfikacja zgłoszeń i priorytety'],
 ['short-form-clipper','Wybór krótkich fragmentów filmu'],
 ['role-intake','Określenie zakresu przed rekrutacją'],
 ['seo-crawlability','SEO i indeksowanie stron, mapy witryn, robots.txt'],
 ['seo-audit','Audyt SEO witryny'],
 ['programmatic-seo','Lokalne SEO, budowa podstron w różnych miejscowościach'],
 ['seo-content-optimizer','Optymalizacja treści pod SEO'],
 ['seo-redirects','Przekierowania stron i migracja SEO'],
 ['seo-images','SEO obrazów, zdjęć i tekstów alternatywnych'],
 ['seo-competitor-research','Analiza konkurencji SEO'],
 ['customer-journey-map','Mapa ścieżki klienta'],
 ['vehicle-troubleshooting','Porządkowanie objawów usterki pojazdu','sample/automotive-skills'],
 ['diesel-specialist','Wstępna analiza objawów silnika Diesla','sample/automotive-skills'],
 ['tire-wheel-advisor','Dobór opon i felg do pojazdu','sample/automotive-skills'],
 ['vehicle-maintenance-planner','Plan przeglądów i konserwacji pojazdu','sample/automotive-skills'],
 ['fleet-manager','Flota pojazdów i harmonogram obsługi','sample/automotive-skills'],
 ['ev-assistant','Obsługa zgłoszeń aut elektrycznych','sample/automotive-skills'],
 ['invoice-check','Sprawdzenie zgodności faktury z zamówieniem'],
 ['invoice-summary','Podsumowanie faktur i stanu płatności'],
 ['vendor-comparison','Porównanie dostawców i ofert'],
 ['customer-support-replies','Odpowiedzi na reklamacje i pytania klientów'],
 ['email-follow-ups','Uprzejme przypomnienia e-mail'],
 ['integration-test-planner','Plan testów integracyjnych'],
 ['incident-postmortem','Analiza przyczyn awarii po przywróceniu usługi'],
 ['data-quality','Ocena jakości danych i priorytetów naprawy'],
 ['data-governance','Odpowiedzialność za jakość danych'],
 ['data-migration-safety','Odwracalna migracja danych'],
 ['market-research','Analiza rynku i konkurencji'],
 ['design-map','Mapa miasta w projekcie graficznym'],
].map(([name,title,repo='sample/skills'],i)=>Object.freeze({name,title,repo,license:'MIT',url:'https://github.com/'+repo+'/blob/'+(i+1).toString(16).padStart(40,'0')+'/skills/'+name+'/SKILL.md'}));
Object.freeze(fixtures);
const cases=[
 ['Opracuj kosztorys i zakres naprawy na podstawie notatek z wizyty technika.','quote-drafter','estimate','estimate-create'],
 ['Klient otrzymał gotową wycenę, zweryfikuj zakres naprawy jacuzzi.',null,'estimate','estimate-review','spa'],
 ['Sprawdź kosztorys naprawy samochodu i zaakceptowany zakres prac.','estimate-reviewer-auto','estimate','estimate-review','automotive'],
 ['Zweryfikuj dostarczoną kalkulację kosztów naprawy pojazdu.','estimate-reviewer-auto','estimate','estimate-review','automotive'],
 ['Zredaguj wiadomość e-mail z gotową wyceną.','quote-email','estimate','estimate-email'],
 ['Wylicz koszt wymiany zamka w drzwiach i przygotuj ofertę.','quote-drafter','estimate','estimate-create','locksmith'],
 ['Nie chodzi o samochód, tylko o jacuzzi. Zweryfikuj kosztorys.',null,'estimate','estimate-review','spa'],
 ['Napraw formularz ze zdjęciami i przekazaniem do bazy.','form-handling','form','form-repair'],
 ['Klienci wypełniają formularze, załączniki nie przechodzą i wyskakuje błąd 403.','form-handling','form','form-repair'],
 ['Napraw walidację formularza w Laravelu i zwracane komunikaty błędów.','form-requests','form','form-repair'],
 ['Zwiększ konwersję formularza zgłoszenia serwisowego.','form-cro','form','form-cro'],
 ['Popraw wyskakujące okno z formularzem i pasek kontaktu.','popup-cro','form','form-popup'],
 ['Przyjmij zgłoszenie dotyczące uszkodzenia samochodu i przekaż technikowi.','service-intake-auto','form','service-intake','automotive'],
 ['Przyjmij zgłoszenie dotyczące awarii sauny i przekaż technikowi.',null,'form','service-intake','spa'],
 ['Sklasyfikuj nowe zgłoszenia klientów według pilności i nadaj priorytety.','ticket-triage','form','ticket-triage'],
 ['Sprawdź w Google Search Console mapę witryny i indeksowanie podstron.','seo-crawlability','seo','seo-sitemap'],
 ['Przeprowadź audyt SEO witryny.','seo-audit','seo','seo-audit'],
 ['Rozplanuj lokalne podstrony dla usług ślusarskich w dzielnicach i miejscowościach pod SEO.','programmatic-seo','seo','seo-local','locksmith'],
 ['Zoptymalizuj treść opisów usług pod pozycjonowanie organiczne.','seo-content-optimizer','seo','seo-content'],
 ['Sprawdź przekierowania 301 po migracji portalu pod kątem SEO.','seo-redirects','seo','seo-redirects'],
 ['Popraw teksty alternatywne zdjęć i SEO obrazów.','seo-images','seo','seo-images'],
 ['Porównaj widoczność SEO konkurencji.','seo-competitor-research','seo','seo-competitor'],
 ['Pokaż mapę Warszawy z rozmieszczeniem wykonawców w Google Maps.',null,'other','unsupported'],
 ['Mobilny spawacz: przygotuj wycenę naprawy spawu bramy.',null,'welding','welding','welding'],
 ['Zdiagnozuj wyciek wanny jacuzzi.',null,'other','physical-repair','spa'],
 ['Ustal usterkę wideodomofonu na posesji.',null,'other','physical-repair','electrical'],
 ['Napraw uszkodzoną rynnę i sprawdź przeciek dachu.',null,'other','physical-repair','roofing'],
 ['Pompa ciepła przestała działać, zdiagnozuj awarię sprężarki.',null,'other','physical-repair','hvac'],
 ['Zbierz objawy usterki samochodu przed wizytą mechanika.','vehicle-troubleshooting','other','vehicle-diagnosis','automotive'],
 ['Silnik Diesla trudno odpala na zimno.','diesel-specialist','other','diesel','automotive'],
 ['Dobierz opony i felgi do samochodu.','tire-wheel-advisor','other','tires','automotive'],
 ['Zaplanuj okresowe przeglądy i konserwację auta.','vehicle-maintenance-planner','other','vehicle-maintenance','automotive'],
 ['Zaplanuj regularne przeglądy samochodów floty.','fleet-manager','other','fleet','automotive'],
 ['Klient zgłosił awarię auta elektrycznego.','ev-assistant','other','ev','automotive'],
 ['Sprawdź, czy faktura wykonawcy zgadza się z zamówieniem.','invoice-check','other','invoice-check'],
 ['Podsumuj faktury i saldo płatności.','invoice-summary','other','invoice-summary'],
 ['Porównaj dostawców części.','vendor-comparison','other','vendor-compare'],
 ['Przygotuj odpowiedź na reklamację klienta.','customer-support-replies','other','customer-reply'],
 ['Napisz przypomnienie e-mail do klienta.','email-follow-ups','other','email-followup'],
 ['Zaplanuj testy integracji między portalem i bazą danych.','integration-test-planner','other','integration-test'],
 ['Przygotuj raport po awarii systemu formularzy po przywróceniu usługi.','incident-postmortem','other','postmortem'],
 ['Oceń jakość danych w bazie wykonawców.','data-quality','other','data-quality'],
 ['Zaplanuj odwracalną migrację danych bazy.','data-migration-safety','other','data-migration'],
 ['Porównaj konkurencyjne ceny usług hydraulicznych oraz popyt na rynku.','market-research','other','market-research','plumbing'],
 ['Napraw formularz i wykonaj audyt SEO witryny.',null,'other','ambiguous'],
 ['Wyślij SMS do klienta i zadzwoń przez iPhone.',null,'other','unsupported'],
 ['Dalej rób wszystko jak wcześniej.',null,'other','unknown']
];
for(const [q,expected,domain,intent,industry] of cases){
 test(q,()=>{
  const r=routeSkill(q,fixtures);assert.equal(r.domain,domain);assert.equal(r.intent,intent);if(industry)assert.equal(r.industry,industry);
  assert.equal(r.needsReview,true);assert.equal(r.status,expected?'CANDIDATES_ONLY':'NO_MATCH');
  if(expected)assert.equal(r.matches[0]?.id,expected);else assert.deepEqual(r.matches,[]);
  for(const candidate of r.matches){assert.equal(candidate.actionsExecuted,false);assert.equal(candidate.reviewRequired,true)}
  assert.deepEqual(routeSkill(q,[...fixtures].reverse()),r);
 });
}
test('long Polish requests are accepted, diacritics optional, no query echo',()=>{
 const q='Napraw formularz ze zdjęciami. '+('Walidacja danych, komunikat błędu i zachowanie danych formularza. '.repeat(11));
 assert.ok(q.length>500);
 const a=routeSkill(q,fixtures);assert.equal(a.matches[0]?.id,'form-handling');
 const b=q.normalize('NFD').replace(/[\u0300-\u036f]/g,'').replace(/ł/g,'l');assert.deepEqual(a,routeSkill(b,fixtures));
 assert.ok(!JSON.stringify(a).includes(q));assert.equal(routeSkill('x'.repeat(3001),fixtures).status,'INVALID_INPUT');
});
test('explicit name lookup retains pinned provenance without executing',()=>{
 for(const item of fixtures){const r=routeSkill('skill: '+item.name,fixtures);assert.equal(r.matches[0]?.id,item.name);assert.equal(r.matches[0]?.pinned,true);assert.equal(r.matches[0]?.actionsExecuted,false);assert.equal(adaptCatalogRecord(item).repo,item.repo)}
});
test('imperatives skontroluj, sprawdz and ocen do not turn review into quote drafting',()=>{
 for(const q of ['Skontroluj kosztorys klienta','Sprawdź kosztorys','Oceń kosztorys klienta','Review customer estimate']){
  const r=routeSkill(q,fixtures);assert.equal(r.status,'NO_MATCH');assert.equal(r.intent,'estimate-review');assert.equal(r.fallbackHint.kind,'LOCAL_ESTIMATE_REVIEW_GUIDANCE');
 }
});
