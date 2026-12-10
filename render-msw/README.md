# Pięć portali Mobilnego Serwisu Warszawa na Render

Każdy portal ma 17 stron z odrębnymi opisami usług i poradnikami. Jeden centralny formularz MSW, czerwony pasek, telefon wyłącznie w Kontakt, bez fikcyjnych opinii i realizacji. Pięć nowych ilustracji fotograficznych wygenerowano do tej paczki; nie są dokumentacją prac firmy.

Budowanie bez zależności: `python3 render-msw/build.py slusarz` (analogicznie spawacz, elektryk, mechanik, maszyny).

Katalog publikacji: `render-msw/public/<klucz>`. Zmienna `PORTAL_ORIGIN` ustawia rzeczywisty adres kanoniczny. `verification.json` przechowuje publiczne znaczniki GSC i ewentualne nazwy plików weryfikacyjnych, bez sekretów. `content.py` zawiera źródło treści, a `assets/` pięć grafik WebP.

Statyczne witryny korzystają z istniejącego repozytorium i osobnej gałęzi `msw-render-portals-20261210`; nie zmieniają gałęzi main ani usług aplikacyjnych. Budowanie nie uruchamia żadnych skryptów istniejących aplikacji.

Przed publikacją: `python3 render-msw/check.py`. Kontrola sprawdza kanoniczne URL, mapy, linki, pojedynczy centralny skrypt, numer tylko w Kontakt, dane strukturalne i podstawowe rozróżnienie treści.

Publikacja, zgłoszenie mapy i indeksacja to odrębne stany. Nie uznawać witryny za zindeksowaną bez wyniku Google.
