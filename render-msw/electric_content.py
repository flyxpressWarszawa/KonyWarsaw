"""MSW electrical offer: authored service information, independent of locality data."""
from copy import deepcopy

SERVICES = [
 ('instalacje-elektryczne-w-domu', 'Elektryk do domu i modernizacja instalacji',
  'Przygotowujemy i modernizujemy punkty elektryczne w domach oraz mieszkaniach. Zaczynamy od potrzeb domowników, stanu istniejących obwodów i możliwości prowadzenia przewodów.',
  'Ustalamy miejsca gniazd, oświetlenia i urządzeń o większej mocy. Rozpoznajemy dostęp do rozdzielnicy, dokumentację instalacji, wymagania odbiorników i etap wykończenia. Rozbudowa kuchni, gabinetu lub garażu wymaga sprawdzenia warunków zasilania; liczba wolnych miejsc na osprzęt nie przesądza o możliwości podłączenia kolejnego urządzenia.',
  'Oddzielnie uzgadniamy diagnostykę, nowe trasy przewodów, osprzęt i prace odtworzeniowe. W zamieszkanym domu planujemy kolejność wyłączeń oraz dostęp do pomieszczeń. Przed zamknięciem zabudowy warto zachować dokumentację przebiegu instalacji. Zakres sprawdzeń i dokumentów po wykonaniu ustalamy w ofercie, zależnie od rodzaju pracy.',
  'Prześlij rzut pomieszczeń lub własny szkic z planowanymi urządzeniami. Dopisz ich modele, etap remontu i informację o dostępnej dokumentacji. Zdjęcie zamkniętej rozdzielnicy i pomieszczenia wystarczy do pierwszej rozmowy; nie zdejmuj osłon do zdjęcia.',
  'Nie zakładamy z góry, że istniejący obwód można rozbudować. Praca przy zasilaniu wspólnym, zabezpieczeniach operatora lub instalacji innego właściciela wymaga ustalenia uprawnień do dostępu. Wykończenie ścian i malowanie nie są automatycznie częścią ceny elektryka.'),
 ('smart-home', 'Smart Home — montaż i rozbudowa sterowania',
  'Łączymy plan sterowania światłem, roletami i wybranymi urządzeniami z możliwościami instalacji. Dobieramy zakres po sprawdzeniu konkretnych modeli i oczekiwanego sposobu obsługi.',
  'Sprawdzamy istniejące sterowniki, sposób zasilania, dostępne przewody, miejsce na moduły i sieć domową. Ustalamy, czy domownik chce obsługi lokalnej, aplikacji, harmonogramów czy scen. Przy rozbudowie zapisujemy modele i wersje urządzeń: wspólna aplikacja albo podobne logo nie gwarantują współpracy wszystkich funkcji.',
  'Zaczynamy od uzgodnionego obwodu lub pomieszczenia, a dopiero po teście rozszerzamy system. Sprawdzamy ręczne sterowanie, reakcję po powrocie zasilania i działanie przy niedostępnej sieci według możliwości wybranego sprzętu. Konta właścicielskie zakładamy lub przekazujemy klientowi. Zmiany scen i dodatkowe integracje wpisujemy do zakresu.',
  'Opisz trzy konkretne sytuacje: na przykład wyjście z domu, wieczorne oświetlenie i opuszczenie rolet. Podaj modele już kupionych urządzeń, system telefonu oraz to, czy ważne jest działanie bez Internetu. Prześlij zdjęcia osprzętu i instrukcje, bez haseł i kodów dostępu.',
  'Nie obiecujemy współpracy dowolnych marek ani działania wszystkich funkcji bez chmury. Możliwości potwierdzamy na podstawie dokumentacji i próby. Sterowanie ogrzewaniem, bramą lub urządzeniem o znaczeniu dla bezpieczeństwa wymaga osobnego uzgodnienia z uwzględnieniem wymagań producenta.'),
 ('montaz-kamer', 'Montaż kamer i monitoringu domu',
  'Planujemy monitoring wejścia, podjazdu lub wybranej części posesji. Rozmowa zaczyna się od tego, co ma być widoczne na obrazie, także po zmroku, a nie od samej liczby kamer.',
  'Oceniamy kadry, odległości do obserwowanego miejsca, oświetlenie i możliwość mocowania. Rozpoznajemy trasy przewodów, zasilanie, dostęp do sieci oraz miejsce rejestratora. Ustalamy, czy potrzebny jest podgląd na miejscu, powiadomienia i dostęp z telefonu. Dobór sposobu zasilania i transmisji zależy od zgodności konkretnych urządzeń.',
  'Przed stałym mocowaniem uzgadniamy kadr. Po montażu sprawdzamy obraz, odtwarzanie zapisu, właściwy czas i dostęp właściciela. Pojemność zapisu oraz czas przechowywania określamy dla wybranych ustawień; nie deklarujemy stałej liczby dni bez znajomości konfiguracji. Omawiamy aktualizacje i sposób dalszej obsługi.',
  'Dołącz zdjęcie miejsca montażu i przykładowego obszaru, który ma być widoczny. Podaj wysokość, możliwość doprowadzenia przewodów i modele posiadanych kamer. Napisz, czy zależy Ci na nagraniu, samym podglądzie czy rozpoznaniu osoby przy wejściu. Nie przesyłaj publicznie loginów do rejestratora.',
  'Położenie kamery, oświetlenie i warunki nocne wpływają na wynik bardziej niż sama rozdzielczość. Zakres obserwacji uzgadniamy z właścicielem i uwzględniamy otoczenie. Nie instalujemy ukrytego dostępu dla serwisu; klient zachowuje kontrolę nad kontami oraz nagraniami.'),
 ('domofony', 'Montaż i naprawa domofonów',
  'Pomagamy przy braku wywołania, słabej słyszalności i problemach z otwieraniem wejścia. Rozpoznajemy, czy usterka dotyczy aparatu, panelu, zasilania czy wspólnej instalacji.',
  'Ustalamy producenta i model, liczbę lokali oraz to, czy inne aparaty działają. Przy wymianie słuchawki sprawdzamy zgodność z systemem, a nie tylko wygląd i liczbę zacisków. W domu z furtką istotne są także zasilanie przy wejściu, stan przewodów i mechaniczne działanie zamknięcia.',
  'Oddzielamy wymianę aparatu w lokalu od ingerencji w część wspólną. Próba po wykonaniu obejmuje wywołanie, rozmowę i zwolnienie wejścia w uzgodnionych warunkach. Jeśli problem leży poza lokalem, ustalamy dalszy dostęp z administratorem. Nie zmieniamy konfiguracji całego budynku na podstawie zgłoszenia pojedynczego lokatora.',
  'Prześlij zdjęcia obudowy słuchawki i panelu, bez demontowania urządzeń. Podaj objaw, numer modelu z dokumentacji i informację, czy sąsiedzi mają ten sam problem. W budynku wspólnym przygotuj kontakt do osoby, która może udostępnić centralę i zaakceptować pracę.',
  'Nie każdy domofon jest zamiennikiem innego. Zakup nowego aparatu przed rozpoznaniem systemu może nie rozwiązać problemu. Dostęp do części wspólnych, zmiana uprawnień i prace przy wejściu wymagają zgody osoby odpowiedzialnej za instalację.'),
 ('wideodomofony', 'Montaż wideodomofonów do domu i furtki',
  'Montujemy i konfigurujemy wideodomofony po sprawdzeniu przewodów, wejścia i sposobu sterowania zamknięciem. Uzgadniamy rozmowę, obraz i otwieranie jako trzy osobne funkcje do sprawdzenia.',
  'Oglądamy miejsce panelu, wysokość montażu, kadr kamery i warunki oświetlenia. Rozpoznajemy przewody między domem a furtką, monitor wewnętrzny, zasilanie oraz istniejący elektrozaczep lub napęd. Przy odbiorze na telefonie sprawdzamy wymagania konkretnego producenta dotyczące sieci i aplikacji.',
  'Dobieramy zgodne elementy zamiast zakładać, że dowolny monitor zadziała z istniejącym panelem. Po montażu przechodzimy przez wywołanie, rozmowę, obraz i otwarcie z obu stron. Ustawiamy zakres funkcji uzgodniony z klientem, a konto główne i instrukcję obsługi przekazujemy właścicielowi.',
  'Dodaj zdjęcia słupka, furtki, miejsca monitora i dokumentacji obecnego zestawu. Opisz liczbę wejść, odległość orientacyjną między budynkiem a panelem i oczekiwaną obsługę z telefonu. Nie odsłaniaj połączeń; do pierwszej oceny wystarcza widok miejsca i opis istniejącej trasy.',
  'Montaż mechaniczny przy cienkim słupku, nietypowej furtce lub braku przewodów może wymagać dodatkowego etapu. Otwarcie bramy, sterowanie furtką i działanie aplikacji zależą od zgodności zestawu. Nie gwarantujemy zdalnego dostępu bez stabilnej sieci i właściwej konfiguracji.'),
 ('zamki-elektroniczne', 'Montaż zamków elektronicznych i kontroli dostępu',
  'Dobieramy zamek elektroniczny lub rozwiązanie dostępu do konkretnych drzwi i sposobu użytkowania. Realizujemy montaż na zlecenie właściciela albo osoby upoważnionej do zarządzania wejściem.',
  'Sprawdzamy typ drzwi, zamek mechaniczny, wkładkę, kierunek otwierania i pracę skrzydła. Ustalamy liczbę użytkowników, potrzebę dostępu gościnnego i wymagania dotyczące zasilania. Opór przy zamykaniu wymaga osobnej oceny; elektronika nie usuwa automatycznie problemu z geometrią drzwi.',
  'Uzgadniamy montaż, konfigurację kont właściciela i sposób wydawania uprawnień. Testujemy zamykanie i otwieranie z obu stron oraz procedurę przewidzianą przez producenta na rozładowanie zasilania. Usunięcie dostępu gościa, zmiana administratora i przekazanie dokumentacji są częścią odbioru uzgodnionego systemu.',
  'Prześlij zdjęcia całych drzwi, okucia i modelu zamka, bez kodów oraz numerów kluczy. Napisz, kto będzie korzystać z wejścia i czy wymagana jest obsługa bez telefonu. W obiekcie wspólnym przygotuj zgodę zarządcy. Wstępną kwalifikację wykonamy bez dostępu do Twojego konta.',
  'Nie każdy zamek pasuje do drzwi przeciwpożarowych, ewakuacyjnych lub systemu obiektowego. Takie przypadki kwalifikujemy oddzielnie według dokumentacji i wymaganych uzgodnień. Nie obchodzimy zabezpieczeń ani nie dodajemy użytkowników bez potwierdzenia upoważnienia.')
]

GUIDES = [
 ('smart-home-przed-zakupem', 'Smart Home: co ustalić przed zakupem urządzeń',
  'Lista funkcji jest lepszym początkiem niż koszyk przypadkowych modułów. Przygotuj oczekiwane zachowanie domu i modele elementów, które już masz.',
  'Zapisz, co ma działać ręcznie, co według harmonogramu i co z telefonu. Wymień aplikacje, bramki i sterowniki. Dodaj informację o przewodach, etapie remontu oraz miejscach z gorszym zasięgiem. Jeżeli nie znasz stanu instalacji, zostaw to jako punkt do sprawdzenia, zamiast zakładać zgodność.',
  'Nie otwieraj puszek ani sterowników do zdjęć. Nie udostępniaj haseł do sieci i aplikacji w pierwszym zapytaniu. Zakup modułów pracujących z instalacją domową skonsultuj przed montażem; dopasowanie obudowy nie oznacza dopasowania elektrycznego.',
  'MSW ustali zakres pierwszego etapu, wymagane elementy i sposób odbioru. Warto sprawdzić jeden uzgodniony scenariusz, ręczne sterowanie i zachowanie po zaniku zasilania, zanim ten sam zestaw obejmie kolejne pomieszczenia. W ofercie rozróżnij montaż urządzeń, konfigurację i późniejsze zmiany automatyzacji.'),
 ('kamery-plan-obserwacji', 'Kamery przy domu: plan kadru, sieci i nagrywania',
  'Kamera do podglądu ogrodu i kamera do rozpoznania osoby przy wejściu mogą wymagać innego ustawienia. Opisz cel, zanim wybierzesz liczbę urządzeń.',
  'Zrób zdjęcia wejścia, podjazdu i planowanych miejsc mocowania z poziomu dostępnego bez drabiny. Dopisz wysokość, oświetlenie nocne, dostęp do przewodów i miejsce rejestratora. Zaznacz, gdzie ma być widoczna twarz lub inny istotny szczegół, a gdzie wystarcza ogólny podgląd.',
  'Nie próbuj samodzielnie sprawdzać przewodów przy zasilaniu. Nie publikuj obrazu z działających kamer, danych logowania ani dokładnego planu zabezpieczeń. Kadr uzgodnij tak, aby odpowiadał potrzebie na Twojej posesji; nie zakładaj automatycznie obserwowania sąsiednich okien lub cudzych drzwi.',
  'Przy odbiorze sprawdź podgląd, zapis i odtworzenie przykładowego nagrania. Ustal, kto ma konto administratora, jak odbierać powiadomienia i jakie ustawienia wpływają na długość archiwum. Nocny obraz warto ocenić w rzeczywistych warunkach oświetlenia, a nie wyłącznie w dzień.'),
 ('domofon-przed-wymiana', 'Domofon nie działa: co sprawdzić przed wymianą aparatu',
  'Brak dźwięku nie przesądza o uszkodzeniu słuchawki. W zgłoszeniu rozróżnij wywołanie, rozmowę i otwieranie wejścia.',
  'Zanotuj, która funkcja zawiodła, czy awaria pojawiła się po remoncie i czy sąsiednie lokale mają ten sam objaw. Zapisz model z dokumentacji lub z widocznej etykiety, jeżeli nie wymaga to demontażu. Zdjęcie panelu i obudowy aparatu pomaga rozpoznać rodzinę systemu.',
  'Nie zwieraj zacisków, nie przepinaj przewodów i nie próbuj resetować wspólnej centrali. Takie działanie może objąć inne lokale. W pierwszej wiadomości nie podawaj kodów wejściowych; dostęp do obiektu uzgodnisz prywatnie po przyjęciu zlecenia.',
  'Przed zakupem nowego aparatu MSW sprawdzi zgodność. Jeżeli potrzebny jest dostęp do instalacji wspólnej, ustal z administratorem osobę udostępniającą urządzenia i zakres zgody. Po naprawie przetestuj wszystkie trzy funkcje, nie tylko dzwonek.'),
 ('wideodomofon-furtka-przygotowanie', 'Wideodomofon przy furtce: przygotowanie do montażu',
  'O komforcie korzystania decydują także miejsce panelu, przewody i mechanika furtki. Te informacje warto zebrać przed wyborem zestawu.',
  'Przygotuj zdjęcia słupka, dojścia i planowanego miejsca monitora. Określ liczbę wejść, potrzebę otwierania furtki lub bramy i istniejące okablowanie. Jeżeli chcesz odbierać połączenie na telefonie, podaj wymagania użytkowników i informację o dostępnej sieci.',
  'Nie otwieraj zasilacza ani puszki przy furtce. Nie wykonuj nowych odkrywek wyłącznie do przygotowania zapytania. Zdjęcia z wcześniejszych prac i instrukcja obecnego zestawu są bardziej przydatne niż samodzielna próba połączenia przypadkowych urządzeń.',
  'MSW uzgodni kompatybilny zestaw, mocowanie, prowadzenie przewodów i zakres konfiguracji. Przy odbiorze sprawdź wywołanie, obraz, rozmowę i sterowanie wejściem. Dopilnuj przekazania konta właściciela oraz informacji o funkcjach wymagających Internetu.'),
 ('zamek-elektroniczny-odbior', 'Zamek elektroniczny: lista kontrolna przy odbiorze',
  'Gotowy montaż to nie tylko otwarcie drzwi aplikacją. Potrzebne są jasne zasady korzystania, uprawnień i zachowania przy utracie zasilania.',
  'Przed wizytą zapisz liczbę użytkowników, sposób wejścia gości i potrzebę obsługi bez telefonu. Zaznacz, czy drzwi obecnie zamykają się lekko. Jeżeli trzeba je dociskać albo unosić klamkę w nietypowy sposób, poinformuj o tym przed doborem elektroniki.',
  'Nie przesyłaj kodów ani kopii kluczy do ogólnych formularzy. Konfigurację wykonuj na koncie właściciela lub upoważnionego zarządcy. W obiekcie ze szczególnymi wymaganiami dotyczącymi drzwi przekaż dokumentację do kwalifikacji przed zakupem zamka.',
  'Przy odbiorze przejdź przez otwieranie i zamykanie z obu stron, usunięcie uprawnienia gościa, rolę administratora i procedurę producenta przy rozładowanej baterii. Zapisz model, instrukcję i wymagany sposób konserwacji. Nie zostawiaj głównego konta przypisanego wyłącznie do telefonu instalatora.'),
 ('elektryk-przed-remontem', 'Elektryk przed remontem: plan gniazd, światła i automatyki',
  'Ustalenie punktów przed wykończeniem ścian ogranicza późniejsze zmiany. Zamiast samej liczby gniazd przygotuj plan korzystania z pomieszczeń.',
  'Na rzucie zaznacz meble, stanowiska pracy, urządzenia kuchenne, oświetlenie i planowane rolety. Dopisz miejsca kamer, monitora wideodomofonu i punktów sieciowych. Wymień modele odbiorników o większej mocy oraz wyposażenia już zamówionego.',
  'Nie oceniaj stanu obwodów po wyglądzie ramki ani samodzielnie nie otwieraj rozdzielnicy. Zachowaj istniejące zdjęcia tras przewodów i dostępną dokumentację. Jeśli planujesz zmiany w częściach wspólnych, wcześniej ustal je z administratorem.',
  'W ofercie MSW rozdzieli rozpoznanie istniejącej instalacji, prowadzenie przewodów, montaż osprzętu i uzgodnione sprawdzenia. Ustal, kto odpowiada za bruzdy, zabudowę i malowanie. Przed zamknięciem ścian warto potwierdzić lokalizację punktów i zachować dokumentację przebiegu instalacji.')
]

def expand_offer(portal):
    p = deepcopy(portal)
    p.update(tag='Dom, który działa po Twojemu',
             title='Elektryk do domu. Smart Home i bezpieczne wejście.',
             intro='Mobilny Serwis Warszawa wykonuje prace elektryczne w domach i mieszkaniach, montuje Smart Home, kamery, domofony, wideodomofony i zamki elektroniczne. Obsługujemy 18 dzielnic Warszawy i okoliczne miejscowości. Dobór urządzeń, zakres oraz termin potwierdzamy dla konkretnego adresu.',
             focus='Elektryka • Smart Home • wejście',
             promise='Od instalacji domowej do wygodnego sterowania i kontroli wejścia.',
             detail='W MSW łączymy diagnostykę instalacji z montażem domowych systemów sterowania, monitoringu i obsługi wejścia. Najpierw poznajemy budynek oraz potrzeby użytkowników, następnie uzgadniamy zgodne urządzenia, sposób wykonania i próbę działania.')
    p['services'] += SERVICES
    p['guides'] += GUIDES
    return p
