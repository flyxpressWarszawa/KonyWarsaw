"""Browseable MSW service-area pages using verified, frozen geographical data.

Each page is a usable destination: local context, a geographic sketch,
neighbouring locations and a client-side brief planner, plus the service scope.
No fictional local branches, travel times or completed jobs are generated.
"""
import csv, html, io, json, math
from pathlib import Path
from urllib.parse import quote
from import_locations import distance

HERE=Path(__file__).resolve().parent
DATA=json.loads((HERE/'locations.json').read_text())
E=lambda v:html.escape(str(v),quote=True)
DISTRICTS=DATA['districts']; TOWNS=DATA['towns']; ALL=DISTRICTS+TOWNS
BY_PATH={p['path'].strip('/'):p for p in ALL}

DISTRICT_NOTES={
 'bemowo': 'Przy planowaniu sterowania roletami zapisz, które okna mają działać razem, a które osobno. Jeśli praca obejmuje osprzęt w mieszkaniu, przygotuj modele obecnych łączników i dostępne instrukcje. Dla kamery lub panelu przy wspólnym wejściu potrzebne będzie osobne uzgodnienie miejsca mocowania z administratorem.',
 'bialoleka': 'Zgłaszając kilka punktów w domu, rozróżnij wejście do budynku, furtkę i bramę. Wideodomofon oraz sterowanie bramą mogą wymagać różnych elementów i osobnych prób. Jeżeli przewody są już ułożone pod nawierzchnią, zachowaj zdjęcia z budowy i dokumentację trasy; nie trzeba robić odkrywek do pierwszej rozmowy.',
 'bielany': 'W modernizacji zamieszkanego lokalu warto ustalić kolejność prac i potrzebne przerwy w zasilaniu. Podaj, które pomieszczenia muszą pozostać dostępne. W przypadku domofonu w budynku wspólnym informacja, czy objaw występuje także u sąsiadów, pomaga odróżnić problem aparatu od usterki instalacji obsługującej więcej lokali.',
 'mokotow': 'Przy łączeniu oświetlenia dekoracyjnego ze Smart Home przygotuj modele opraw, zasilaczy i ściemniaczy. Sam wybór aplikacji nie potwierdza zgodności całego zestawu. Jeśli zadanie dotyczy wejścia do apartamentu lub lokalu, opisz także mechaniczne działanie drzwi i zasady udostępnienia części wspólnej ekipie.',
 'ochota': 'Wymiana gniazd albo łączników może wymagać sprawdzenia puszek i przewodów, a nie tylko dopasowania koloru ramki. Przy zgłoszeniu podaj liczbę punktów i rodzaj ściany, jeśli go znasz. Zdjęcie wykonaj bez demontażu. Dla urządzeń przy wspólnych drzwiach wcześniej ustal osobę upoważnioną do zaakceptowania prac.',
 'praga-poludnie': 'Jeśli chcesz połączyć kamerę przy wejściu z odbiorem na telefonie, rozdziel oczekiwania dotyczące podglądu, powiadomień i zapisu. Te funkcje nie są tym samym. Przy wymianie wideodomofonu przygotuj model panelu i monitora; wygląd nowego urządzenia nie przesądza o współpracy z istniejącą instalacją.',
 'praga-polnoc': 'Zgłaszając problem z domofonem w lokalu, wskaż oddzielnie brak wywołania, rozmowy i zwolnienia zamka. Jeżeli występuje kilka usterek, zapisz kolejność ich pojawienia. Prace przy wspólnym panelu lub zasilaczu wymagają dostępu uzgodnionego z administratorem, dlatego warto przygotować kontakt do odpowiedzialnej osoby.',
 'rembertow': 'Przy planie monitoringu domu zaznacz na prostym szkicu wejście, podjazd oraz miejsce rejestratora. Opisz, gdzie oczekujesz rozpoznania osoby, a gdzie wystarcza ogólny podgląd. Odległość od kamery, kadr i światło po zmroku ustalamy osobno; sama liczba kamer nie opisuje kompletnego zadania.',
 'srodmiescie': 'Przy montażu w lokalu z recepcją lub ochroną podaj warunki wejścia, dostępne godziny pracy i miejsce rozładunku. Jeżeli praca obejmuje elementy wspólne albo obiekt z odrębnymi wymaganiami dotyczącymi wykończenia, przygotuj wymagane uzgodnienia. Dokumentacja istniejącego systemu pozwala ograniczyć ryzyko niepotrzebnej wymiany sprawnych elementów.',
 'targowek': 'Dla rozbudowy Smart Home przygotuj listę elementów, które już działają, i tych, które dopiero mają powstać. Wskaż oczekiwane ręczne sterowanie, sceny oraz obsługę z telefonu. Jeśli zgłaszasz jednocześnie domofon, opisz go jako osobne zadanie; wspólna aplikacja nie oznacza wspólnego zasilania i okablowania.',
 'ursus': 'Przy zmianie układu kuchni lub stanowiska pracy zacznij od planu mebli i modeli urządzeń. Dopiero wtedy można określić położenie punktów, potrzebny zakres zmian i sposób prowadzenia przewodów. W wykończonym wnętrzu uzgodnij także odtworzenie powierzchni; cena elektryki nie obejmuje go automatycznie.',
 'ursynow': 'Jeśli planujesz automatykę kilku pomieszczeń, przygotuj jeden codzienny scenariusz do sprawdzenia w pierwszym etapie. Może to być wieczorne oświetlenie lub wyjście z domu. Zapisz oczekiwane działanie przy braku Internetu i po powrocie zasilania, aby dobrać urządzenia do potrzeb domowników.',
 'wawer': 'Przy urządzeniach na posesji ważne są osobne informacje o budynku i wejściu od ulicy. Zaznacz trasę do furtki, miejsca kamer i dostępne zasilanie. Jeżeli drzwi lub furtka obecnie wymagają dociskania, opisz to przed doborem elektronicznego zamknięcia; sterownik nie zastąpi poprawnego działania mechaniki.',
 'wesola': 'Dla kamery przy podjeździe przygotuj zdjęcie kadru z bezpiecznie dostępnego miejsca i informację o oświetleniu nocnym. W zgłoszeniu rozróżnij istniejące przewody, planowaną nową trasę i połączenie bezprzewodowe. Docelowy sposób komunikacji dobieramy po sprawdzeniu miejsca oraz wymagań konkretnego zestawu.',
 'wilanow': 'Przy modernizacji wejścia do domu można wspólnie zaplanować wideodomofon, kamerę i zamek elektroniczny, ale każda funkcja wymaga sprawdzenia. Ustal sposób wejścia gości, odbiór połączeń i obsługę bez telefonu. W pierwszej wiadomości wystarczą zdjęcia urządzeń oraz opis potrzeb; kody i hasła przekaż wyłącznie w uzgodniony sposób.',
 'wlochy': 'Jeśli zgłaszasz montaż lamp na większej wysokości, podaj wysokość pomieszczenia, ciężar oprawy i możliwość dojścia. Dla osprzętu przy wejściu przygotuj zdjęcie podłoża i obecnego urządzenia. Te informacje pozwalają zaplanować mocowanie, dostęp i potrzebny sprzęt zanim zostanie potwierdzona wizyta.',
 'wola': 'Dla kamery lub kontroli dostępu w lokalu firmowym wskaż osobę akceptującą zakres oraz właściciela kont administracyjnych. Uzgodnij, kto będzie odbierał system i przyznawał uprawnienia użytkownikom. Po zakończeniu główne konto powinno pozostać pod kontrolą klienta, a nie być dostępne wyłącznie z telefonu instalatora.',
 'zoliborz': 'Przy doborze zamka elektronicznego opisz rodzaj drzwi, okucia i obecne działanie zamknięcia. Dopisz, czy z wejścia będą korzystać dzieci, goście lub osoby bez smartfona. W budynku wspólnym ustal także zasady montażu przy drzwiach lokalu i ewentualnego dostępu do instalacji wspólnych.'
}

TOPICS=[
 ('instalacje-elektryczne-w-domu','Elektryk do domu','Punkty, obwody, oświetlenie i modernizacja. Podaj objaw lub plan nowych urządzeń; istniejącą instalację kwalifikujemy przed rozbudową.','elektryk-przed-remontem'),
 ('smart-home','Smart Home','Światło, rolety i uzgodnione sceny. Przygotuj modele urządzeń i opisz, co ma działać ręcznie, lokalnie albo z telefonu.','smart-home-przed-zakupem'),
 ('montaz-kamer','Kamery i monitoring','Wejście, podjazd i wybrana część posesji. Ustalamy kadr, sposób zapisu, sieć, zasilanie i przekazanie dostępu właścicielowi.','kamery-plan-obserwacji'),
 ('domofony','Domofony','Wywołanie, rozmowa i otwieranie wejścia. Rozpoznajemy system przed doborem aparatu i ustalamy dostęp do części wspólnej.','domofon-przed-wymiana'),
 ('wideodomofony','Wideodomofony','Panel przy wejściu, monitor, furtka i aplikacja według możliwości zestawu. Sprawdzamy zgodność, przewody oraz warunki mocowania.','wideodomofon-furtka-przygotowanie'),
 ('zamki-elektroniczne','Zamki elektroniczne','Dobór do konkretnych drzwi, montaż i uprawnienia. Uzgadniamy obsługę gości, konta właściciela i procedury producenta.','zamek-elektroniczny-odbior')
]

def nearby(p,items,count=4):
    return sorted((x for x in items if x['path']!=p['path']),key=lambda x:distance((p['lat'],p['lon']),(x['lat'],x['lon'])))[:count]

def km(value):return f'{value:.1f}'.replace('.',',')

def direction(p):
    lat0,lon0=DATA['reference_point']['lat'],DATA['reference_point']['lon']
    east=(p['lon']-lon0)*math.cos(math.radians(lat0)); north=p['lat']-lat0
    bearing=(math.degrees(math.atan2(east,north))+360)%360
    return ['północ','północny wschód','wschód','południowy wschód','południe','południowy zachód','zachód','północny zachód'][int((bearing+22.5)//45)%8]

def card(p):
    detail=('Warszawa · '+str(len(p['areas']))+' obszarów MSI') if p['category']=='district' else ('gmina '+p['commune']+' · powiat '+p['county'])
    terms=' '.join([p['name'],p['commune'],p['county']]+p.get('areas',[]))
    return f'<a class="location-card" href="{E(p["path"])}" data-location-card data-search="{E(terms)}" data-county="{E(p["county"])}"><span class="eyebrow">{E("Dzielnica Warszawy" if p["category"]=="district" else p["kind"])}</span><h3>{E(p["name"])}</h3><p>{E(detail)}</p><span class="card-link">Zakres i zgłoszenie <span aria-hidden="true">↗</span></span></a>'

def location_cards(items):return '<div class="location-grid">'+''.join(card(p) for p in items)+'</div>'

def teaser():
    return '<section class="coverage-teaser"><div><span class="eyebrow">Blisko Twojego adresu</span><h2>18 dzielnic. 200 miejscowości. Jedna firma MSW.</h2><p>Wybierz lokalizację, sprawdź zakres i przygotuj opis prac przy domu. Zgłoszenie obejmie elektrykę, automatykę, monitoring i obsługę wejścia.</p></div><div class="actions"><a class="button" href="/warszawa/">Dzielnice Warszawy</a><a class="button secondary" href="/okolice-warszawy/">Miasta i wsie w okolicy</a></div></section>'

def topic_cards():
    return '<div class="topic-grid">'+''.join(f'<article class="topic-card" id="temat-{slug}"><span class="topic-number">0{i}</span><h3>{E(title)}</h3><p>{E(desc)}</p><a class="text-link" href="/uslugi/{slug}/">Zakres prac</a><a href="/poradniki/{guide}/">Przygotowanie do wizyty</a></article>' for i,(slug,title,desc,guide) in enumerate(TOPICS,1))+'</div>'

def brief_planner(p):
    location='Warszawa — '+p['name'] if p['category']=='district' else p['name']+' (gmina '+p['commune']+', powiat '+p['county']+')'
    subarea=''
    if p.get('areas'):
        subarea='<label>Obszar dzielnicy<select name="area"><option value="">Wskaż przybliżony obszar</option>'+''.join(f'<option>{E(a)}</option>' for a in p['areas'])+'</select></label>'
    return f'''<section class="brief-section" id="planer"><div class="section-heading"><div><span class="eyebrow">Przygotuj konkretne zapytanie</span><h2>Co mamy zrobić przy Twoim adresie?</h2></div><p>Wybory tworzą opis do skopiowania lub wysłania przez WhatsApp. Zdjęcia i dane kontaktowe dodasz w centralnym formularzu. Wybory w planerze nie rezerwują wizyty.</p></div>
<form class="brief-planner" data-location="{E(location)}" data-page="{E(p['path'])}"><div><fieldset><legend>Wybierz potrzebne usługi</legend><div class="brief-topics">{''.join(f'<label><input type="checkbox" name="topic" value="{E(title)}">{E(title)}</label>' for _,title,_,_ in TOPICS)}</div></fieldset><div class="brief-fields"><label>Rodzaj obiektu<select name="object"><option>Dom jednorodzinny</option><option>Mieszkanie lub apartament</option><option>Lokal firmowy</option><option>Wejście wspólne lub osiedle</option></select></label><label>Etap prac<select name="stage"><option>Nowy montaż</option><option>Rozbudowa istniejącego systemu</option><option>Naprawa lub diagnostyka</option><option>Plan przed remontem</option></select></label><label>Przewody i dokumentacja<select name="cabling"><option>Do sprawdzenia podczas kwalifikacji</option><option>Mam dokumentację istniejących przewodów</option><option>Potrzebna nowa trasa przewodów</option></select></label>{subarea}</div><p class="small">W prywatnym zgłoszeniu dopisz ulicę, objaw lub plan funkcji oraz dostęp do miejsca pracy. Nie dodawaj haseł, kodów wejściowych ani dokumentów tożsamości.</p></div><div class="brief-result"><label for="brief-text">Twój opis dla MSW</label><textarea id="brief-text" rows="11" readonly aria-describedby="brief-status">Dzień dobry, proszę o ustalenie zakresu prac w lokalizacji: {E(location)}. Usługa i szczegóły do uzgodnienia.</textarea><div class="actions"><button type="button" class="button" data-copy-brief>Skopiuj opis</button><a class="button secondary" data-send-brief href="https://wa.me/48570933114?text={quote('Dzień dobry, proszę o ustalenie zakresu prac: '+location)}" target="_blank" rel="noopener">Wyślij przez WhatsApp</a></div><button type="button" class="text-link quote">Formularz ze zdjęciami</button><p id="brief-status" class="small" role="status">Skopiowany opis możesz wkleić do formularza ze zdjęciami.</p></div></form></section>'''

def make_map(p,neighbours,out):
    points=[p]+neighbours
    lat0=p['lat'];lon0=p['lon'];cos=math.cos(math.radians(lat0))
    xy=[((x['lon']-lon0)*cos*111.195,(x['lat']-lat0)*111.195) for x in points]
    xs=[x for x,y in xy];ys=[y for x,y in xy]
    xmin,xmax=min(xs),max(xs);ymin,ymax=min(ys),max(ys)
    scale=min(490/max(xmax-xmin,1),250/max(ymax-ymin,1))
    positions=[(320+(x-(xmin+xmax)/2)*scale,205-(y-(ymin+ymax)/2)*scale) for x,y in xy]
    cx,cy=positions[0]
    parts=[f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 410" role="img"><title>Położenie: {E(p["name"])} i pobliskie lokalizacje</title><desc>Punkty PRNG. Numery odpowiadają liście pod szkicem. Połączenia pokazują położenie, nie trasy drogowe.</desc><rect width="640" height="410" rx="20" fill="#eef4fa"/>']
    for x in range(40,640,40):parts.append(f'<path d="M{x} 50V365" stroke="#d6e1ec"/>')
    for y in range(65,380,40):parts.append(f'<path d="M35 {y}H605" stroke="#d6e1ec"/>')
    parts.append('<path d="M585 92V35m0 0-5 12m5-12 5 12" stroke="#102740" stroke-width="2" fill="none"/><text x="585" y="25" text-anchor="middle" fill="#102740" font-family="sans-serif" font-size="15">N</text>')
    for i,(x,y) in enumerate(positions[1:],1):
        parts.append(f'<path d="M{cx:.1f} {cy:.1f}L{x:.1f} {y:.1f}" stroke="#92a9c1" stroke-width="2" stroke-dasharray="5 5"/><circle cx="{x:.1f}" cy="{y:.1f}" r="16" fill="#183d65"/><text x="{x:.1f}" y="{y+5:.1f}" text-anchor="middle" fill="white" font-family="sans-serif" font-weight="bold" font-size="14">{i}</text>')
    parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="14" fill="#c42032" stroke="white" stroke-width="4"/><text x="26" y="390" fill="#52647a" font-family="sans-serif" font-size="14">Szkic położenia · dane PRNG · bez tras drogowych</text></svg>')
    name=p['category']+'-'+p['slug']+'.svg';folder=out/'assets'/'maps';folder.mkdir(exist_ok=True)
    (folder/name).write_text(''.join(parts))
    return '/assets/maps/'+name

def local_context(p,neighbours):
    if p['category']=='district':
        area_buttons=''.join(f'<li>{E(a)}</li>' for a in p['areas'])
        return f'<div><h2>Warszawa — {E(p["name"])}: przygotowanie wizyty</h2><p>{E(DISTRICT_NOTES[p["slug"]])}</p><p>Wybierz obszar dzielnicy w planerze poniżej, a dokładną ulicę i warunki wejścia podaj już prywatnie. Nazwa obszaru pomaga opisać miejsce, ale nie potwierdza automatycznie terminu przyjazdu.</p><h3>Obszary MSI w tej dzielnicy</h3><ul class="area-tags">{area_buttons}</ul><p class="small">Podział i nazwy: <a href="{E(p["source"])}" target="_blank" rel="noopener">ZDM Warszawa, Miejski System Informacji</a>. Są to obszary miasta, nie oddziały MSW.</p></div>'
    nearest=neighbours[0]
    same=[t for t in TOWNS if t['commune_id']==p['commune_id'] and t['path']!=p['path']]
    same_links=', '.join(f'<a href="{E(t["path"])}">{E(t["name"])}</a>' for t in nearby(p,same,4))
    additional=(f'<p>Inne lokalizacje z tej samej gminy w naszym wykazie: {same_links}. Jeśli Twój adres dotyczy jednej z nich, wybierz właściwą stronę, aby opis zgłoszenia zawierał poprawną miejscowość.</p>' if same else '<p>Jeśli realizacja ma odbyć się w innej wsi lub mieście, wybierz właściwą miejscowość w wykazie. Nie przypisujemy pobliskiego adresu automatycznie do tej samej gminy.</p>')
    return f'<div><h2>{E(p["name"])} — właściwa lokalizacja zgłoszenia</h2><p>Ta strona dotyczy miejscowości <strong>{E(p["name"])}</strong>: gmina {E(p["commune"])}, powiat {E(p["county"])}, województwo {E(p["region"])}. W rejestrze PRNG jest to {E(p["kind"])}. Przy powtarzających się nazwach gmina i powiat pomagają wskazać prawidłowe miejsce pracy.</p><p>Kierunek od punktu odniesienia w centrum Warszawy: <strong>{E(direction(p))}</strong>; odległość orientacyjna w linii prostej: <strong>{km(p["centre_km"])} km</strong>. To informacja o położeniu miejscowości. Trasa samochodem i koszt dojazdu wymagają osobnego sprawdzenia dla ulicy oraz numeru posesji.</p>{additional}<p>Najbliższy punkt z listy lokalizacji na szkicu to <a href="{E(nearest["path"])}">{E(nearest["name"])}</a>, około {km(distance((p["lat"],p["lon"]),(nearest["lat"],nearest["lon"])))} km w linii prostej. Poniższe odsyłacze ułatwiają przejście do sąsiedniego obszaru; nie oznaczają dostępności ekipy ani czasu przyjazdu.</p></div>'

def local_page(p,cta,out):
    district=p['category']=='district';loc='Warszawa '+p['name'] if district else p['name']
    neighbours=nearby(p,DISTRICTS,2)+nearby(p,TOWNS,2) if district else nearby(p,TOWNS,4)
    map_path=make_map(p,neighbours,out)
    neighbour_links=''.join(f'<li><span>{i}</span><div><a href="{E(n["path"])}">{E("Warszawa — " if n["category"]=="district" else "")}{E(n["name"])}</a><small>{E("dzielnica Warszawy" if n["category"]=="district" else "gmina "+n["commune"])} · {km(distance((p["lat"],p["lon"]),(n["lat"],n["lon"])))} km w linii prostej</small></div></li>' for i,n in enumerate(neighbours,1))
    title=f'Elektryk {loc} — dom i Smart Home | MSW'
    desc=f'{loc}: elektryk do domu, Smart Home, montaż kamer, domofonów, wideodomofonów i zamków elektronicznych. Zakres, lokalizacja i zgłoszenie do MSW.'
    photo='<figure class="local-photo"><img src="/assets/elektryk-smart-entry.webp" width="1536" height="1024" alt="Ilustracja montażu wideodomofonu, kamery i zamka elektronicznego przy wejściu do domu" fetchpriority="high"><figcaption>Ilustracja AI przygotowana do oferty. Nie przedstawia realizacji w tej lokalizacji.</figcaption></figure>'
    hero=f'<section class="local-hero"><div><span class="eyebrow">MSW z dojazdem · {E("dzielnica Warszawy" if district else "powiat "+p["county"])}</span><p class="lead">{E(loc)}: nasza firma przyjmuje zgłoszenia dotyczące elektryki domowej, Smart Home, montażu kamer, domofonów, wideodomofonów i zamków elektronicznych. Wybierz potrzebny zakres i przygotuj opis do uzgodnienia wizyty.</p><div class="actions"><a class="button" href="#planer">Przygotuj zgłoszenie</a><a class="button secondary" href="#uslugi-lokalnie">Wybierz usługę</a></div><p class="small">Obsługa mobilna MSW. Termin, koszt dojazdu i zgodność urządzeń potwierdzamy indywidualnie.</p></div>{photo}</section>'
    context='<section class="local-context">'+local_context(p,neighbours)+f'<aside class="geo-panel"><span class="eyebrow">Twoja okolica</span><img src="{map_path}" width="640" height="410" loading="lazy" alt="Szkic położenia: {E(p["name"])} i cztery pobliskie lokalizacje"><ol class="geo-legend">{neighbour_links}</ol><p class="small">Czerwony punkt: {E(p["name"])}. Punkty pochodzą z PRNG. Linie na szkicu nie są trasami przejazdu ani granicami obsługi.</p></aside></section>'
    work='<section id="uslugi-lokalnie"><div class="section-heading"><div><span class="eyebrow">Wykonuje Mobilny Serwis Warszawa</span><h2>Zakres prac przy domu i wejściu</h2></div><p>Wybierz temat, aby zobaczyć sposób przygotowania i warunki montażu. Zgodność oceniamy dla konkretnych urządzeń, przewodów oraz budynku.</p></div>'+topic_cards()+'</section>'
    handover='<section class="split"><div><span class="eyebrow">Od pomysłu do działającego systemu</span><h2>Co uzgadniamy przed pracą</h2><p>Oddzielamy rozpoznanie istniejącej instalacji, montaż, prowadzenie przewodów, materiały i konfigurację. Jeżeli zakres wymaga ingerencji w część wspólną, potrzebne są właściwe uzgodnienia i dostęp. Zmiany po rozpoznaniu omawiamy przed wykonaniem.</p><a class="text-link" href="/cennik/">Zasady wyceny w MSW</a></div><div><h2>Co sprawdzić przy odbiorze</h2><ul class="checks"><li>Działanie uzgodnionych funkcji, sterowania ręcznego i dostępu z telefonu, jeśli jest częścią zlecenia.</li><li>Konto właściciela, zasady udostępniania uprawnień i dokumentację zamontowanych modeli.</li><li>Procedury producenta przy braku zasilania lub sieci oraz zakres dalszej obsługi.</li></ul></div></section>'
    source=f'<section class="source-note"><h2>Położenie i obszar dojazdu</h2><p>Podstawowy obszar MSW to Warszawa i okolice do około 80 km. Dokładny adres, rzeczywistą trasę i możliwość przyjazdu potwierdzamy po przyjęciu zapytania. Ta strona opisuje obsługę wyjazdową, nie lokalny punkt przyjęć.</p><p class="small">Źródło nazw i punktów geograficznych: <a href="{E(DATA["provenance"]["prng"])}" target="_blank" rel="noopener">Państwowy Rejestr Nazw Geograficznych, GUGiK</a>; dane odczytane 11 grudnia 2026. Punkt PRNG {E(p["prng_id"])}{E(" · SIMC "+p["simc"] if p["simc"] else "")}. Odległość od centrum obliczono dla punktu odniesienia 52,229676°N, 21,012229°E; nie jest to lokalizacja siedziby MSW.</p><div class="actions"><a class="button secondary" href="/warszawa/">Wszystkie dzielnice</a><a class="button secondary" href="/okolice-warszawy/">Wszystkie miejscowości</a></div></section>'
    body=hero+context+work+brief_planner(p)+handover+cta('Uzgodnij wizytę MSW: '+loc)+source
    return title,desc,body

def directory(items,is_district,cta):
    heading='Elektryk — 18 dzielnic Warszawy | MSW' if is_district else 'Elektryk — 200 miejscowości pod Warszawą | MSW'
    desc='Wybierz lokalizację usługi MSW: elektryk do domu, Smart Home, kamery, domofony, wideodomofony i zamki elektroniczne.'
    other='<a href="/okolice-warszawy/">Miasta i wsie pod Warszawą</a>' if is_district else '<a href="/warszawa/">Dzielnice Warszawy</a>'
    text=('Wybierz dzielnicę, a na jej stronie znajdziesz obszary MSI, zakres prac i planer zgłoszenia. Wyszukiwarka rozpoznaje także nazwy obszarów, na przykład Tarchomin, Sadyba lub Stara Miłosna.' if is_district else 'Wykaz obejmuje 200 samodzielnych miejscowości: 35 miast i 165 wsi w 49 gminach. Każda ma własną stronę z zakresem usług, danymi gminy i planerem zgłoszenia. Kolejność poniżej zaczyna się od miejsc najbliższych punktowi odniesienia w centrum Warszawy.')
    select=''
    if not is_district:
        counties=sorted({p['county'] for p in items})
        select='<label for="county-filter">Powiat<select id="county-filter" data-county-filter><option value="">Wszystkie powiaty</option>'+''.join(f'<option>{E(c)}</option>' for c in counties)+'</select></label>'
    return heading,desc,f'''<p class="lead">{E(text)}</p><p>{other} · <a href="/uslugi/">Pełny zakres usług</a> · <a href="/lokalizacje.csv" download>Pobierz wykaz lokalizacji CSV</a></p><section class="coverage-directory" data-coverage-directory><div class="directory-filters"><label for="location-search">Znajdź {'dzielnicę lub obszar' if is_district else 'miejscowość lub gminę'}<input id="location-search" data-location-search type="search" placeholder="{'Dzielnica lub obszar MSI' if is_district else 'Nazwa miejscowości albo gminy'}" autocomplete="off"></label>{select}</div><p class="directory-status" data-location-status role="status">Liczba lokalizacji: {len(items)}.</p>{location_cards(items)}<p data-location-empty hidden>Brak dopasowania. Zmień nazwę lub filtr powiatu. Możesz także zapytać o dojazd w formularzu MSW.</p></section><section class="split"><div><h2>Jedna firma, różne potrzeby domu</h2><p>MSW wykonuje diagnostykę i prace elektryczne, montuje systemy Smart Home, kamery i urządzenia obsługi wejścia. Nie musisz rozpoznawać usterki samodzielnie. Wybór właściwej lokalizacji i kilka zdjęć pozwalają przygotować rozmowę o zakresie.</p><p>Na stronie miejscowości wybierzesz typ obiektu, etap prac i interesujące usługi. Planer utworzy opis, który skopiujesz do formularza albo prześlesz na WhatsApp. Wizyta i cena wymagają późniejszego potwierdzenia przez MSW.</p></div><div><h2>Jak czytać wykaz</h2><p>Podstawowy obszar to Warszawa i okolice do około 80 km. Lokalizacje są miejscami obsługi wyjazdowej; nie oznaczają oddziałów. Ostateczny dojazd zależy od ulicy, warunków pracy i dostępności ekipy.</p><p>Źródła nazw: <a href="{E(DATA['provenance']['districts'])}">ZDM Warszawa — MSI</a> i <a href="{E(DATA['provenance']['prng'])}">GUGiK — PRNG</a>. Dane odczytano 11 grudnia 2026. Kolejność miejscowości wynika z odległości w linii prostej od punktu odniesienia w centrum Warszawy; nie określa czasu przejazdu.</p></div></section>'''+cta('Opisz plan instalacji lub usterkę')

def add_location_pages(add,cta,out):
    # Data gates: actual localities only; each page needs provenance, administrative context,
    # geometry, neighbouring pages and a functional brief planner. Missing data aborts publication.
    assert len(DISTRICTS)==18 and len(TOWNS)==200 and len(BY_PATH)==218
    for p in ALL:
        assert p['prng_id'] and p['source'] and p['commune'] and p['county']
        assert 51.7<p['lat']<52.8 and 20.1<p['lon']<21.9
        assert p['areas'] if p['category']=='district' else p['kind'] in ['miasto','wieś']
        title,desc,body=local_page(p,cta,out)
        add(p['path'].strip('/'),title,desc,body,'local')
    for path,items,is_district in [('warszawa',DISTRICTS,True),('okolice-warszawy',TOWNS,False)]:
        title,desc,body=directory(items,is_district,cta);add(path,title,desc,body,'directory')
    buffer=io.StringIO();writer=csv.writer(buffer);writer.writerow(['nazwa','typ','gmina','powiat','sciezka','zrodlo'])
    for p in ALL:writer.writerow([p['name'],'dzielnica' if p['category']=='district' else p['kind'],p['commune'],p['county'],p['path'],p['source']])
    (out/'lokalizacje.csv').write_text('\ufeff'+buffer.getvalue())

def local_schema(slug,origin):
    p=BY_PATH[slug];district=p['category']=='district'
    area={'@type':'Place','name':('Warszawa — ' if district else '')+p['name'],
          'geo':{'@type':'GeoCoordinates','latitude':p['lat'],'longitude':p['lon']},
          'containedInPlace':{'@type':'AdministrativeArea','name':('Warszawa' if district else 'gmina '+p['commune']+', powiat '+p['county'])}}
    return {'@context':'https://schema.org','@type':'Service','name':'MSW — elektryka domowa, Smart Home i obsługa wejścia',
        'url':origin+p['path'],'areaServed':area,
        'provider':{'@type':'Organization','name':'Mobilny Serwis Warszawa','url':'https://mobilny-serwis-warszawa.pl/'}}
