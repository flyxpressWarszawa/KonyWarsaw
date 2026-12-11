# Pięć portali Mobilnego Serwisu Warszawa na Render

Portal elektryczny ma 249 stron (18 dzielnic i 200 miejscowości). Portale spawalniczy i ślusarski mają po 269 stron (18 dzielnic i 220 miejscowości). Każdy z trzech zawiera 11 usług, 10 poradników, 2 katalogi i 8 stron głównych/informacyjnych. Portale mechanika i naprawy maszyn mają po 17 stron. Jeden centralny formularz MSW, czerwony pasek, telefon wyłącznie w Kontakt, bez fikcyjnych opinii i realizacji. Ilustracje fotograficzne wygenerowano do tej paczki; nie są dokumentacją prac firmy.

Budowanie bez zależności: `python3 render-msw/build.py slusarz` (analogicznie spawacz, elektryk, mechanik, maszyny).

Katalog publikacji: `render-msw/public/<klucz>`. Zmienna `PORTAL_ORIGIN` ustawia rzeczywisty adres kanoniczny. `verification.json` przechowuje publiczne znaczniki GSC i ewentualne nazwy plików weryfikacyjnych, bez sekretów. `content.py` zawiera źródło treści, a `assets/` pięć grafik WebP.

Statyczne witryny korzystają z istniejącego repozytorium i osobnej gałęzi `msw-render-portals-20261210`; nie zmieniają gałęzi main ani usług aplikacyjnych. Budowanie nie uruchamia żadnych skryptów istniejących aplikacji.

Przed publikacją: `python3 render-msw/check.py`. Kontrola sprawdza kanoniczne URL, mapy, linki, pojedynczy centralny skrypt, numer tylko w Kontakt, dane strukturalne i podstawowe rozróżnienie treści.

Publikacja, zgłoszenie mapy i indeksacja to odrębne stany. Nie uznawać witryny za zindeksowaną bez wyniku Google.


## Rozbudowa elektryczna — 11 grudnia 2026

`electric_content.py` zawiera opisy 6 nowych usług i 6 poradników. `electric_locations.py` buduje lokalne strony z geograficznym szkicem, sąsiednimi lokalizacjami, obszarami MSI i planerem zgłoszenia, który nie zapisuje danych na serwerze. Otworzenie WhatsApp przygotowuje treść; nie wysyła jej automatycznie. Lokalizacje to obszar dojazdu, nie oddziały MSW.

`locations.json`: 18 dzielnic i 200 miejscowości (35 miast, 165 wsi; 49 gmin), dane PRNG/GUGiK i MSI/ZDM. Zbiór wyklucza części miast i wsi jako osobne miejscowości; powtarzające się nazwy rozstrzyga gminą i położeniem. Odległości są w linii prostej od jawnego punktu w centrum Warszawy; nie są trasami, kosztami ani czasem dojazdu. GML źródłowy pobrano z WFS podanego w metadanych zbioru; SHA-256 źródła jest zapisane w JSON. `import_locations.py` odtwarza wybór z tego GML i odczytów stron ZDM. Build używa wyłącznie zamrożonego JSON, bez pobierania danych.

Bramki publikacji: pełne 18+200 lokalizacji, istniejące identyfikatory źródłowe, nazwy gmin/powiatów, współrzędne, właściwe typy miejscowości, osobny adres kanoniczny, brak uszkodzonych linków, schemat Service bez fikcyjnego adresu firmy, działający planer i czytelność na telefonie. Nie tworzymy 6×218 kopii fraz usługowych: każda lokalizacja ma jedną stronę obejmującą ofertę i odsyłacze do pełnych opisów usług.

Weryfikacja wdrożenia obejmuje kontrolę liczby URL w sitemap, HTTP, indeksowalności i zachowania katalogu/planera. Monitorowanie indeksacji odbywa się w istniejącej usłudze GSC; pozytywne zgłoszenie mapy nie stanowi dowodu zindeksowania każdego URL. Powrót: przywrócenie poprzedniego commitu na tej izolowanej gałęzi przez nowy commit, bez force push.


## Spawacz i Ślusarz — 11 grudnia 2026

`trade_content.py` zawiera dwie osobne oferty: po sześć nowych usług i sześć nowych poradników. `trade_locations.py` buduje dla każdej branży 18 stron dzielnic oraz 200 stron samodzielnych miejscowości z istniejącego zweryfikowanego zbioru. Obie branże zachowują wcześniejsze adresy, odrębne treści, ceny i zasady kwalifikacji. Nowe grafiki są oznaczone jako ilustracje AI, nie zdjęcia realizacji.

Planer ma 11 usług i pola odpowiadające branży. Spawacz zbiera rodzaj elementu, etap i dane materiałowe; ślusarz rodzaj wejścia, zakres i stan dostępu do drzwi. Wiadomość pozostaje szkicem do skopiowania lub wysłania przez klienta. Konta, kody i zdjęcia nacięć kluczy nie są potrzebne we wstępnym zgłoszeniu.

Do testowania poza katalogiem roboczym można użyć `MSW_BUILD_ROOT=/tmp/msw-render-public python3 render-msw/build.py`; tę samą zmienną przyjmuje `check.py`. Domyślne ścieżki publikacji Render pozostają w `render-msw/public/<klucz>`. Budowanie wszystkich pięciu portali daje 821 indeksowalnych stron HTML: 249 elektryk, po 269 spawacz i ślusarz oraz po 17 mechanik i maszyny. Kontrola statyczna wymaga kompletu 18+200 dla elektryka i 18+220 dla dwóch pozostałych branż.

## Kolejna seria 20 miejscowości

`trade_extra_locations.json` dodaje 20 samodzielnych wsi do portali spawacza i ślusarza. Nazwy, gminy, powiaty, punkty i SIMC pochodzą z wcześniejszego zestawienia MSW opartego na PRNG (11 grudnia 2026). Nie uzupełniamy nieznanych numerów identyfikacyjnych PRNG. Wspólny portal elektryczny zachowuje dotychczasowe 200 miejscowości. Dwie mapy witryn mają po 269 URL; wdrożenie następuje automatycznie po zatwierdzeniu zmian w gałęzi usług Render.
