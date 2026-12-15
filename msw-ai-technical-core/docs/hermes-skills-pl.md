# Hermes MSW — polskie wyszukiwanie umiejętności (kandydat)

**Stan 2026-12-14: kod przygotowany, wyłącznie offline. Nie jest podłączony do produkcyjnej wyszukiwarki Rejestru AI ani natywnego agenta Hermes.**

Istniejący katalog MSW raportował 746 procedur GitHub w trybie read-only. W próbie "Klient przysłał kosztorys, sprawdź zakres naprawy" wyszukiwanie długiej frazy zwróciło 0 wyników; skrót "kosztorys" zwrócił m.in. repair-estimate-reviewer (tylko branża samochodowa). Ten moduł normalizuje opisy PL/EN i dobiera kandydatów z podanego rejestru według branży. Nie wykonuje instrukcji znalezionych w katalogu.

## Źródła do cogodzinnej kolejki (metadane, nie automatyczna instalacja)

- https://github.com/topics/skill-builder
- https://github.com/sickn33/agentic-awesome-skills
- https://github.com/topics/codex-skills
- https://www.eesel.ai/blog/hermes-agent-alternatives — tylko artykuł porównawczy, nie repozytorium z kodem.

Katalog AAS raportuje 3778 pozycji według CATALOG.md wygenerowanego 2026-12-13. LICENSE i LICENSE-CONTENT rozdzielają oryginalny kod MIT i tekst CC BY 4.0, ale licencje upstream poszczególnych umiejętności należy weryfikować osobno. Traktuj Risk / critical jako sygnał wymagający odrębnego audytu.

## Użycie offline

ESM w Node.js 20+ (bez dodatkowych zależności):

~~~js
import {routeSkill} from './skill-match.mjs';
const wynik = routeSkill('Klient przysłał kosztorys, sprawdź zakres naprawy', katalog);
~~~

Katalog to już zweryfikowane obiekty {id, title, description, domain, repo, sha}. Wynik zwraca jedynie kandydatów (CANDIDATES_ONLY) i needsReview=true; brak dopasowania to NO_MATCH. Nie przekazuj żadnych danych osobowych klientów do szukania po publicznych repozytoriach.

## Kryteria instalacji i integracji

1. GitHub: repo, ścieżka, przypięty commit SHA, lokalne SHA-256, licencja, autor.
2. Przed aktywacją: zależności, zgodność Hermes/Codex/GPT, audyt prompt-injection / połączeń zewnętrznych / żądań sekretów.
3. Testy izolowane na fikcyjnych danych. Przegląd, rollback, weryfikacja uprawnień.
4. Integracja wyłącznie przez istniejący autoryzowany adapter Rejestru AI MSW — nie dodawać publicznego endpointu ani nie omijać istniejącego HOLD. Nie wpisywać danych dostępowych.
5. Oddzielić liczniki discovered, indexed, reviewed, approved, installed, activated, tested_live.

Testy: cd msw-ai-technical-core && npm test. Wstępnie 9/9 testów nowego modułu przeszło lokalnie (fixture tylko sztuczne opisy).

**Ważne:** zapis GitHub, lokalny test ani notatka w bazie wiedzy nie dowodzą, że Hermes załadował lub zastosował adapter w produkcji.

## Dodatkowe zabezpieczenia trafności

Router wymaga sygnału danej dziedziny w metadanych. Dla naprawy formularza preferuje walidację, obsługę błędów i przyjęcie zgłoszenia zamiast montażu klipu wideo, marketingu lub procedury z niezwiązanej branży; nie zakłada konkretnego frameworka. Zwykła mapa nie jest mapą witryny. Przy jawnym zapytaniu o spawanie bramy lub furtki i braku specjalistycznego wyniku `NO_MATCH` może zawierać wyłącznie wskazówkę `LOCAL_WELDING_GUIDANCE_REVIEW`, z `exactMatch=false`, `reviewRequired=true` oraz `actionsExecuted=false`. Nie wskazuje ona narzędzia do wykonania, nie zmienia statusu dopasowania ani nie wywołuje lokalnego katalogu. Powiązanie z istniejącą, autoryzowaną wiedzą lokalną wymaga przeglądu integracji. Testy są syntetyczne, bez prywatnych danych katalogu.

## Weryfikacja routera PL, 15.12.2026

Rozdzielono zamiar, domenę i branżę oraz zastosowano wymagane sygnały kontekstu. Zwiększono limit opisu do 3000 znaków. Wyszukiwanie jawne: `skill: nazwa`. Wyniki pozostają kandydatami do przeglądu, bez wykonywania narzędzi. Przy rozpoznanej niejednoznaczności lub braku specjalisty: NO_MATCH.

Testy lokalne publiczne: 88/88 (26 dotychczasowych + 50 nowych + 12 testów smoke, katalog fikcyjny). Audyt prywatny: 117/117, w tym 81 etykietowanych przykładów i sprawdzenie 746/746 jawnych identyfikatorów; wynik rozwojowy, nie gwarancja produkcji. Nie publikujemy kopii prywatnego katalogu ani poleceń użytkowników. Integracja w natywnej instancji wymaga odrębnego sprawdzenia wersji i potwierdzenia działania. Nie zmieniono polityki HOLD archiwum. Bez nowych zależności, wywołań modeli ani kosztów API.
