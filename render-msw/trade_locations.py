"""Local welding/locksmith destinations with verified geography and useful inquiry tools."""
import csv,io,json
from pathlib import Path
from urllib.parse import quote
from electric_locations import DATA,DISTRICTS,TOWNS as BASE_TOWNS,E,nearby,km,location_cards,make_map,local_context
from import_locations import distance
from trade_content import PROFILES

# The trade-only expansion leaves the electric portal's 200 verified locations intact.
TOWNS=sorted(BASE_TOWNS+json.loads(Path(__file__).with_name('trade_extra_locations.json').read_text())['towns'],key=lambda item:item['centre_km'])
ALL=DISTRICTS+TOWNS

# These are preparation scenarios, not claims about the age/type of local buildings or past jobs.
NOTES={
 'bemowo':('Przy naprawie bramy opisz, czy skrzydło opadło, czy pękło połączenie. Dodaj widok słupka i drugiego zawiasu. Jeżeli działa napęd, podaj jego model i warunki wyłączenia przed pracą.',
           'Jeżeli klucz działa przy otwartych drzwiach, a po zamknięciu stawia opór, opisz także szczeliny i ślady tarcia. Wymiana wkładki i regulacja skrzydła są różnymi zakresami do ustalenia.'),
 'bialoleka':('Przy ogrodzeniu z furtką pokaż obie strony wejścia i miejsce współpracy z zamkiem. Naprawa metalu powinna uwzględniać późniejsze zamykanie, powłokę oraz urządzenia znajdujące się przy słupku.',
              'Dla furtki połączonej z domofonem rozróżnij ręczne zatrzaskiwanie i otwieranie przyciskiem. Podaj, czy problem występuje także po dociskaniu skrzydła; nie odsłaniaj przewodów do zdjęcia.'),
 'bielany':('Jeśli praca dotyczy poręczy lub balustrady, przygotuj widok całego odcinka i wszystkich jego mocowań. Zaznacz możliwość zamknięcia przejścia. Nie obciążaj uszkodzonej części do wykonania demonstracji.',
            'Przy wejściu wspólnym przygotuj kontakt do osoby upoważnionej do zlecenia i odbioru pracy. Opisz oddzielnie problem zamka, klamki i samozamykacza, zamiast zakładać wymianę jednego elementu.'),
 'mokotow':('Przy metalowej podstawie mebla podaj także rodzaj blatu, szkła lub tapicerki. Uzgodnienia obejmą demontaż i oczekiwane wykończenie. Samo zbliżenie pęknięcia nie pokaże wszystkich warunków naprawy.',
            'Przy wymianie wkładki w apartamencie pokaż okucie z obu dostępnych stron. Nie przesyłaj nacięć klucza. Dopisz, czy wejście współpracuje z nakładką elektroniczną albo wspólnym systemem budynku.'),
 'ochota':('Przy naprawie w użytkowanym lokalu wskaż godziny udostępnienia i możliwość wydzielenia strefy. Opisz otaczające powierzchnie oraz potrzebę demontażu części; organizacja stanowiska wpływa na zakres wizyty.',
           'Jeśli drzwi zaczęły ocierać po remoncie, napisz, co zmieniło się przy progu, posadzce lub uszczelkach. Zdjęcie całego skrzydła i miejsca tarcia pomoże zaplanować ocenę okuć.'),
 'praga-poludnie':('Dla nierdzewnej poręczy lub wyposażenia przygotuj oznaczenie materiału z dokumentacji i oczekiwane wykończenie. Napisz, czy powierzchnia styka się z żywnością albo wodą; zastosowanie ma znaczenie przy kwalifikacji.',
                  'W zamku wielopunktowym rozróżnij opór klamki i klucza. Jeśli wejście pozostaje otwarte, przydatne są widoczne oznaczenia listwy. Zgodność nowej części sprawdzamy przed jej doborem.'),
 'praga-polnoc':('Jeśli metalowy element był wcześniej naprawiany, opisz, kiedy i gdzie ponownie pękł. Pokaż sąsiednie połączenie oraz całość. Powtórne uszkodzenie może wymagać szerszej oceny niż odtworzenie jednej spoiny.',
                'Dla drzwi z nietypowym lub starszym okuciem zachowaj oznaczenia i dostępną dokumentację. Nie zamawiaj przypadkowego zamiennika. Najpierw ustalamy funkcje, wymiary i możliwość zachowania działania całego wejścia.'),
 'rembertow':('Przy naprawie elementu na posesji przygotuj orientacyjne wymiary i informację o dostępie samochodu oraz zasilaniu. Potrzebne warunki uzgadniamy przed przyjazdem; nie zakładaj, że każdy punkt można naprawić bez demontażu.',
             'Przy furtce albo drzwiach domu podaj, czy problem dotyczy klucza, klamki czy ustawienia skrzydła. Jeśli mocowanie jest luźne, nie poruszaj nim do demonstracji; pokaż bezpiecznie całość i oznaczenia.'),
 'srodmiescie':('Przy pracy w obiekcie z recepcją lub ochroną podaj warunki wejścia, miejsce rozładunku i osobę akceptującą zakres. Uzgodnij czas udostępnienia; prace gorące wymagają właściwego przygotowania strefy.',
               'Dla lokalu z recepcją uzgodnij wejście serwisu i osobę odbierającą naprawę. Jeżeli drzwi pełnią szczególną funkcję ochronną, przekaż informację wynikającą z dokumentacji przed doborem nowych okuć.'),
 'targowek':('Przy stelażu, stojaku albo wózku pokaż także koła, stopy i miejsca obciążenia. Zapisz sposób używania i wcześniejsze przeróbki. Ocena połączenia obejmuje współpracę części, nie tylko widoczne pęknięcie.',
             'Jeżeli wejście niedomyka się tylko czasami, opisz częstotliwość i okoliczności. Podaj samozamykacz, zaczep i warunki na wejściu. Przyjęcie zgłoszenia nie przesądza, który element wymaga wymiany.'),
 'ursus':('Jeśli uszkodzony profil jest malowany proszkowo, ustal oczekiwany wygląd po naprawie. Pokaż większą powierzchnię i miejsce ubytku; punktowe odtworzenie powłoki może wymagać osobnego uzgodnienia estetycznego.',
          'Przy przekazaniu mieszkania rozdziel potrzebę zmiany wkładki od naprawy drzwi. Zapisz liczbę kompletów kluczy i działanie okuć, a zmianę systemu uzgodnij z właścicielem lub zarządcą.'),
 'ursynow':('Przy metalowych schodach lub podeście pokaż podparcia i dostęp do uszkodzenia. Zaznacz, czy można odłączyć przejście. Naprawa spoiny nie jest automatycznie oceną całej konstrukcji.',
            'Jeżeli rozważasz zamek elektroniczny, opisz też obsługę bez telefonu i potrzeby domowników. Wstępną ocenę zaczynamy od mechaniki drzwi oraz zgodności konkretnego modelu z okuciem.'),
 'wawer':('Dla bramy i ogrodzenia na posesji pokaż słupek, zawias i korozję przy podstawie. Napisz o napędzie oraz dostępie z obu stron. Niestabilne podłoże wymaga innego rozpoznania niż pęknięta spoina.',
          'Przy zamku w furtce istotne jest także działanie zawiasu i słupka. Podaj obecność elektrozaczepu i warunki zamykania po obu stronach. Nowy mechanizm nie usunie sam odkształcenia metalowego wejścia.'),
 'wesola':('Przy częściach aluminiowych przygotuj przeznaczenie i oznaczenie z dokumentacji. Nie potwierdzamy stopu na podstawie wyglądu. Możliwość demontażu i funkcja elementu wpływają na kwalifikację naprawy.',
           'Jeśli drzwi wymagają unoszenia lub mocnego dociskania, napisz, od kiedy występuje objaw. Dodaj widok szczelin i dostępne oznaczenia zawiasów; regulację dobieramy do konkretnego systemu.'),
 'wilanow':('Przy naprawie widocznego elementu posesji lub wnętrza ustal oczekiwany efekt powierzchni. Zdjęcia całości, uszkodzenia i powłoki pozwalają rozdzielić naprawę metalową od dalszego wykończenia.',
            'Przy modernizacji wejścia można wspólnie rozpoznać wkładkę, mechanikę drzwi i dobór elektroniki. Podaj sposób wejścia gości oraz oczekiwaną obsługę bez telefonu. Hasła i kody pozostaw poza pierwszym zgłoszeniem.'),
 'wlochy':('Przy ciężkiej ramie lub bramie określ możliwość podparcia i potrzebę sprzętu do przemieszczania. Nie podnoś elementu sam do fotografii. Zasilanie i organizację stanowiska ustalamy przed potwierdzeniem wizyty.',
           'Przy ciężkich drzwiach pokaż całość i miejsca mocowania. Nie zdejmuj skrzydła samodzielnie do zdjęcia. Jeżeli pracuje samozamykacz, dopisz jego model oraz objaw domykania.'),
 'wola':('W wyposażeniu firmowym podaj osobę akceptującą zakres i czas wyłączenia części z pracy. Zapisz oczekiwane obciążenie oraz dostępną dokumentację. Przeróbki i odbiór wymagają konkretnych ustaleń przed wykonaniem.',
         'Przy firmowej kontroli dostępu wskaż administratora systemu i osobę upoważnioną do odbioru. Rozdzielamy mechanikę wejścia od zasilania oraz konfiguracji, aby zakres odpowiedzialności był jasny.'),
 'zoliborz':('Przy poręczy lub dekoracyjnej konstrukcji pokaż mocowanie do podłoża i oczekiwane wykończenie. Zaznacz elementy wrażliwe obok miejsca naprawy. Bezpieczeństwo stanowiska kwalifikujemy podczas rozpoznania.',
             'Jeżeli zależy Ci na zachowaniu wyglądu okucia, dodaj zdjęcia obu stron drzwi i oznaczenia mechanizmu. Dobór części uwzględnia funkcję oraz zgodność, a nie sam kształt szyldu.')
}

class TradeCoverage:
    def __init__(self,key,portal):
        self.key=key;self.p=PROFILES[key];self.portal=portal
        self.by_path={p['path'].strip('/'):p for p in ALL}
        self.note_index=0 if key=='spawacz' else 1
        assert len(DISTRICTS)==18 and len(TOWNS)==220 and len(self.by_path)==238
        assert all(d['slug'] in NOTES for d in DISTRICTS)

    def teaser(self):
        p=self.p
        return f'<section class="coverage-teaser"><div><span class="eyebrow">Mobilny Serwis Warszawa</span><h2>{E(p["label"])}: 18 dzielnic i {len(TOWNS)} miejscowości.</h2><p>Wybierz miejsce pracy, sprawdź zakres i przygotuj zgłoszenie ze szczegółami potrzebnymi do uzgodnienia wizyty.</p></div><div class="actions"><a class="button" href="/warszawa/">Dzielnice Warszawy</a><a class="button secondary" href="/okolice-warszawy/">Miasta i wsie w okolicy</a></div></section>'

    def topic_cards(self):
        return '<div class="topic-grid">'+''.join(f'<article class="topic-card"><span class="topic-number">0{i}</span><h3>{E(title)}</h3><p>{E(desc)}</p><a class="text-link" href="/uslugi/{slug}/">Zakres prac</a><a href="/poradniki/{guide}/">Przygotowanie zgłoszenia</a></article>' for i,(slug,title,desc,guide) in enumerate(self.p['topics'],1))+'</div>'

    def planner(self,loc):
        p=self.p;location='Warszawa — '+loc['name'] if loc['category']=='district' else loc['name']+' (gmina '+loc['commune']+', powiat '+loc['county']+')'
        areas=''
        if loc.get('areas'):areas='<label>Obszar dzielnicy<select name="area"><option value="">Wskaż przybliżony obszar</option>'+''.join(f'<option>{E(a)}</option>' for a in loc['areas'])+'</select></label>'
        options=lambda values:''.join(f'<option>{E(v)}</option>' for v in values)
        return f'''<section class="brief-section" id="planer"><div class="section-heading"><div><span class="eyebrow">Przygotuj opis dla MSW</span><h2>Jaki zakres mamy wycenić?</h2></div><p>Planer tworzy tekst do skopiowania lub wiadomości WhatsApp. Zdjęcia i dokładny adres przekażesz prywatnie w centralnym formularzu. Wybory nie rezerwują wizyty.</p></div><form class="brief-planner" data-location="{E(location)}" data-page="{E(loc['path'])}" data-preparation-label="{E(p['prep_label'])}" data-object-label="Element lub obiekt"><div><fieldset><legend>Potrzebne usługi</legend><div class="brief-topics">{''.join(f'<label><input type="checkbox" name="topic" value="{E(x[1])}"><span>{E(x[1])}</span></label>' for x in self.portal['services'])}</div></fieldset><div class="brief-fields"><label>Element lub obiekt<select name="object">{options(p['objects'])}</select></label><label>Etap prac<select name="stage">{options(p['stages'])}</select></label><label>{E(p['prep_label'])}<select name="cabling">{options(p['prep_options'])}</select></label>{areas}</div><p class="small">{E(p['prompt'])}</p></div><div class="brief-result"><label for="brief-text">Twój opis dla MSW</label><textarea id="brief-text" rows="11" readonly aria-describedby="brief-status">Dzień dobry, proszę o ustalenie zakresu prac: {E(location)}. Usługa: {E(p['label'])}.</textarea><div class="actions"><button class="button" type="button" data-copy-brief>Skopiuj opis</button><a class="button secondary" data-send-brief href="https://wa.me/48570933114?text={quote('Dzień dobry, interesuje mnie usługa '+p['lower']+': '+location)}" target="_blank" rel="noopener">Wyślij przez WhatsApp</a></div><button class="text-link quote" type="button">Formularz ze zdjęciami</button><p class="small" id="brief-status" role="status">Skopiuj opis i wklej go w formularzu MSW.</p></div></form></section>'''

    def context(self,loc,neighbours):
        if loc['category']!='district':return local_context(loc,neighbours)
        note=NOTES[loc['slug']][self.note_index]
        tags=''.join(f'<li>{E(a)}</li>' for a in loc['areas'])
        return f'<div><h2>Warszawa — {E(loc["name"])}: przygotowanie wizyty</h2><p>{E(note)}</p><p>Wybierz obszar dzielnicy w planerze i wskaż potrzebną usługę. Dokładną ulicę, warunki wejścia i pilność przekaż już w prywatnym zgłoszeniu. Nazwa obszaru pomaga opisać miejsce; dostępność i termin potwierdza MSW.</p><h3>Obszary MSI w dzielnicy</h3><ul class="area-tags">{tags}</ul><p class="small">Podział i nazwy: <a href="{E(loc["source"])}" target="_blank" rel="noopener">ZDM Warszawa, Miejski System Informacji</a>. Są to obszary miasta, nie oddziały MSW.</p></div>'

    def local_page(self,loc,cta,out):
        p=self.p;is_district=loc['category']=='district';name=('Warszawa ' if is_district else '')+loc['name']
        suffix='naprawy metalu' if self.key=='spawacz' else 'zamki i drzwi'
        title=p['label']+' '+name+' — '+suffix+' | MSW'
        desc=name+': '+p['label']+' MSW z dojazdem. '+('Bramy, ogrodzenia, balustrady, stal, aluminium i inox.' if self.key=='spawacz' else 'Zamki, wkładki, regulacja drzwi i zamki elektroniczne.')+' Zakres i zgłoszenie.'
        neighbours=nearby(loc,DISTRICTS,2)+nearby(loc,TOWNS,2) if is_district else nearby(loc,TOWNS,4)
        map_path=make_map(loc,neighbours,out)
        photo=f'<figure class="local-photo"><img src="/assets/{E(p["image"])}" width="1536" height="1024" alt="{E(p["image_alt"])}" fetchpriority="high"><figcaption>Ilustracja AI przygotowana do oferty. Nie przedstawia realizacji w tej lokalizacji.</figcaption></figure>'
        hero=f'<section class="local-hero"><div><span class="eyebrow">MSW z dojazdem · {E("dzielnica Warszawy" if is_district else "powiat "+loc["county"])}</span><p class="lead">{E(name)}: nasza firma przyjmuje zgłoszenia obejmujące {E(p["scope"])}. Wybierz potrzebne prace i przygotuj informacje do uzgodnienia zakresu oraz wizyty.</p><div class="actions"><a class="button" href="#planer">Przygotuj zgłoszenie</a><a class="button secondary" href="#uslugi-lokalnie">Wybierz usługę</a></div><p class="small">Mobilny Serwis Warszawa. Termin, koszt dojazdu i możliwość wykonania potwierdzamy dla konkretnego adresu.</p></div>{photo}</section>'
        legend=''.join(f'<li><span>{i}</span><div><a href="{E(n["path"])}">{E("Warszawa — " if n["category"]=="district" else "")}{E(n["name"])}</a><small>{E("dzielnica Warszawy" if n["category"]=="district" else "gmina "+n["commune"])} · {km(distance((loc["lat"],loc["lon"]),(n["lat"],n["lon"])))} km w linii prostej</small></div></li>' for i,n in enumerate(neighbours,1))
        geography='<section class="local-context">'+self.context(loc,neighbours)+f'<aside class="geo-panel"><span class="eyebrow">Twoja okolica</span><img src="{map_path}" width="640" height="410" loading="lazy" alt="Szkic położenia: {E(loc["name"])} i pobliskie lokalizacje"><ol class="geo-legend">{legend}</ol><p class="small">Czerwony punkt: {E(loc["name"])}. Punkty PRNG; linie nie przedstawiają tras drogowych ani granic dojazdu.</p></aside></section>'
        services='<section id="uslugi-lokalnie"><div class="section-heading"><div><span class="eyebrow">Wykonuje Mobilny Serwis Warszawa</span><h2>'+E('Naprawy spawalnicze przy domu i w obiekcie' if self.key=='spawacz' else 'Sprawne drzwi i kontrola dostępu')+'</h2></div><p>Wybierz temat, aby zobaczyć zakres, przygotowanie i warunki wykonania. Pełny katalog zawiera także pozostałe specjalizacje MSW.</p></div>'+self.topic_cards()+'<p class="all-services-link"><a class="text-link" href="/uslugi/">Zobacz wszystkie 11 usług w tym portalu</a></p></section>'
        handover='<section class="split"><div><span class="eyebrow">Jasne ustalenia przed pracą</span><h2>Zakres, części i sposób wykonania</h2><p>'+E(p['work'])+'</p><p>'+E(self.portal['pricing'])+'</p><a class="text-link" href="/cennik/">Zasady wyceny w MSW</a></div><div><h2>Co ustalamy przy odbiorze</h2><ul class="checks">'+''.join('<li>'+E(s)+'</li>' for s in p['handover'])+'</ul></div></section>'
        id_note=('Punkt PRNG '+loc['prng_id']+' · ' if loc['prng_id'] else '')+('SIMC '+loc['simc'] if loc['simc'] else '')
        source=f'<section class="source-note"><h2>Położenie i obszar dojazdu</h2><p>MSW działa mobilnie w Warszawie i okolicach do około 80 km. Dokładną trasę, dostęp i termin ustalamy po zapoznaniu się ze zgłoszeniem. Ta strona opisuje obsługę wyjazdową, nie lokalny punkt przyjęć.</p><p class="small">Źródło nazw i położenia: <a href="{E(DATA["provenance"]["prng"])}" target="_blank" rel="noopener">PRNG, GUGiK</a>; dane odczytane 11 grudnia 2026. {E(id_note)}. Odległości są w linii prostej. Punkt odniesienia w centrum Warszawy 52,229676°N, 21,012229°E nie jest adresem siedziby MSW.</p><div class="actions"><a class="button secondary" href="/warszawa/">Wszystkie dzielnice</a><a class="button secondary" href="/okolice-warszawy/">Wszystkie miejscowości</a></div></section>'
        return title,desc,hero+geography+services+self.planner(loc)+handover+cta('Uzgodnij zakres z MSW: '+name)+source

    def directory(self,items,is_district,cta):
        p=self.p;title=p['label']+' — '+('18 dzielnic Warszawy' if is_district else f'{len(TOWNS)} miejscowości pod Warszawą')+' | MSW'
        desc=p['label']+' MSW z dojazdem. Wybierz dzielnicę, miasto lub wieś, poznaj zakres i przygotuj zgłoszenie do naszej firmy.'
        other='<a href="/okolice-warszawy/">Miasta i wsie pod Warszawą</a>' if is_district else '<a href="/warszawa/">Dzielnice Warszawy</a>'
        lead=('Każda z 18 dzielnic ma własną stronę z zakresem usług, obszarami MSI i planerem zgłoszenia. Wyszukiwarka rozpoznaje także nazwy obszarów, na przykład Tarchomin, Sadyba i Stara Miłosna.' if is_district else f'Wybierz jedną z {len(TOWNS)} samodzielnych miejscowości: {sum(x["kind"]=="miasto" for x in TOWNS)} miast i {sum(x["kind"]=="wieś" for x in TOWNS)} wsi w {len({(x["commune"],x["county"]) for x in TOWNS})} gminach. Każda ma własną stronę z danymi gminy i powiatu, zakresem usług oraz planerem. Kolejność rozpoczyna się od miejsc najbliższych punktowi odniesienia w centrum Warszawy.')
        select=''
        if not is_district:select='<label for="county-filter">Powiat<select id="county-filter" data-county-filter><option value="">Wszystkie powiaty</option>'+''.join(f'<option>{E(c)}</option>' for c in sorted({x['county'] for x in items}))+'</select></label>'
        body=f'<p class="lead">{E(lead)}</p><p>{other} · <a href="/uslugi/">Pełny zakres usług</a> · <a href="/lokalizacje.csv" download>Pobierz wykaz lokalizacji CSV</a></p><section class="coverage-directory" data-coverage-directory><div class="directory-filters"><label for="location-search">Znajdź {E("dzielnicę lub obszar" if is_district else "miejscowość lub gminę")}<input id="location-search" data-location-search type="search" placeholder="Nazwa lokalizacji" autocomplete="off"></label>{select}</div><p class="directory-status" data-location-status role="status">Liczba lokalizacji: {len(items)}.</p>'+location_cards(items)+'<p data-location-empty hidden>Brak dopasowania. Zmień nazwę lub filtr powiatu albo zapytaj o dojazd w formularzu MSW.</p></section>'
        body+='<section class="split"><div><h2>'+E('Spawacz MSW: od oceny uszkodzenia do naprawy' if self.key=='spawacz' else 'Ślusarz MSW: od objawu do sprawnego wejścia')+'</h2><p>'+E(self.portal['detail'])+'</p><p>Na stronie lokalizacji wybierzesz usługi, rodzaj elementu i etap prac. Planer utworzy opis do schowka lub wiadomości WhatsApp. Zdjęcia i dokładny adres możesz następnie przekazać prywatnie w centralnym formularzu MSW.</p><p>'+E(self.portal['pricing'])+'</p></div><div><h2>Jak czytać wykaz</h2><p>To miejsca obsługi wyjazdowej w Warszawie i okolicach do około 80 km. Nie są oddziałami MSW. Zakres, termin oraz koszt dojazdu potwierdzamy dla ulicy i warunków konkretnej pracy.</p><p>Źródła nazw: <a href="'+E(DATA['provenance']['districts'])+'">ZDM Warszawa — MSI</a> i <a href="'+E(DATA['provenance']['prng'])+'">GUGiK — PRNG</a>. Dane odczytano 11 grudnia 2026. Odległość od centrum jest linią prostą, nie trasą ani czasem przyjazdu.</p></div></section>'
        return title,desc,body+cta('Prześlij opis i zdjęcia do MSW')

    def add_pages(self,add,cta,out):
        for loc in ALL:
            assert (loc['prng_id'] or loc['simc']) and loc['source'] and loc['commune'] and loc['county']
            assert 51.7<loc['lat']<52.8 and 20.1<loc['lon']<21.9
            assert loc.get('areas') if loc['category']=='district' else loc['kind'] in ['miasto','wieś']
            title,desc,body=self.local_page(loc,cta,out);add(loc['path'].strip('/'),title,desc,body,'local')
        for path,items,is_district in [('warszawa',DISTRICTS,True),('okolice-warszawy',TOWNS,False)]:
            title,desc,body=self.directory(items,is_district,cta);add(path,title,desc,body,'directory')
        buf=io.StringIO();w=csv.writer(buf);w.writerow(['nazwa','typ','gmina','powiat','sciezka','zrodlo'])
        for x in ALL:w.writerow([x['name'],'dzielnica' if x['category']=='district' else x['kind'],x['commune'],x['county'],x['path'],x['source']])
        (out/'lokalizacje.csv').write_text('\ufeff'+buf.getvalue())

    def schema(self,slug,origin):
        loc=self.by_path[slug];district=loc['category']=='district'
        return {'@context':'https://schema.org','@type':'Service','name':'MSW — '+self.p['label']+' z dojazdem',
          'url':origin+loc['path'],'provider':{'@type':'Organization','name':'Mobilny Serwis Warszawa','url':'https://mobilny-serwis-warszawa.pl/'},
          'areaServed':{'@type':'Place','name':('Warszawa — ' if district else '')+loc['name'],
            'geo':{'@type':'GeoCoordinates','latitude':loc['lat'],'longitude':loc['lon']},
            'containedInPlace':{'@type':'AdministrativeArea','name':'Warszawa' if district else 'gmina '+loc['commune']+', powiat '+loc['county']}}}
