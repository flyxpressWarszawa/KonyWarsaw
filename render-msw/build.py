#!/usr/bin/env python3
"""Dependency-free static build; one isolated output per Render service."""
import html, json, os, shutil, sys
from pathlib import Path
from urllib.parse import quote
from xml.sax.saxutils import escape
from content import PORTALS

HERE=Path(__file__).resolve().parent
FORM='https://msw-zgloszenia-klientow.mobilny-serwis.chatgpt.site'
MAIN='https://mobilny-serwis-warszawa.pl'
DATE='2026-12-10'
E=lambda s:html.escape(str(s),quote=True)

def build(key):
 p=PORTALS[key]; covered=key in ['elektryk','spawacz','slusarz'];extra_image=None;guide_map={}
 if key=='elektryk':
  from electric_content import expand_offer
  from electric_locations import add_location_pages,teaser,local_schema
  p=expand_offer(p);extra_image='elektryk-smart-entry.webp'
 elif key in ['spawacz','slusarz']:
  from trade_content import expand_offer,related_map
  from trade_locations import TradeCoverage
  p=expand_offer(p,key);coverage=TradeCoverage(key,p)
  add_location_pages=coverage.add_pages;teaser=coverage.teaser;local_schema=coverage.schema
  extra_image=coverage.p['image'];guide_map=related_map(key)
 page_date='2026-12-11' if covered else DATE
 origin=os.environ.get('PORTAL_ORIGIN',f'https://{p["name"]}.onrender.com').rstrip('/')
 out=Path(os.environ.get('MSW_BUILD_ROOT',str(HERE/'public')))/key
 if out.exists():shutil.rmtree(out)
 (out/'assets').mkdir(parents=True)
 for name in ['site.css','site.js']:shutil.copyfile(HERE/name,out/'assets'/name)
 shutil.copyfile(HERE/'assets'/f'{key}.webp',out/'assets'/'hero.webp')
 if extra_image:shutil.copyfile(HERE/'assets'/extra_image,out/'assets'/extra_image)
 verification=json.loads((HERE/'verification.json').read_text()) if (HERE/'verification.json').exists() else {}
 token=verification.get(origin,verification.get('default',''))
 pages={}
 def add(slug,title,desc,body,kind='page',faq=None):
  if slug in ['zasieg','o-msw','informacje-o-danych']:title+=' — '+p['label']
  pages[slug]=(title,desc,body,kind,faq)
 def cards(items,section):
  return '<div class="cards">'+''.join(f'<a class="card searchable" href="/{section}/{E(x[0])}/" data-search="{E(x[1]+" "+x[2])}"><span class="eyebrow">{E("Usługa MSW" if section=="uslugi" else "Poradnik klienta")}</span><h3>{E(x[1])}</h3><p>{E(x[2])}</p><span class="card-link">{E("Poznaj zakres" if section=="uslugi" else "Przeczytaj poradnik")}</span></a>' for x in items)+'</div>'
 def cta(title='Opowiedz nam, co nie działa'):
  return f'<section class="intake-panel"><div><span class="eyebrow">Bezpośrednio do MSW</span><h2>{E(title)}</h2><p>Opisz problem, podaj miejsce i dodaj zdjęcia w centralnym formularzu. Zgłoszenie pozwala nam przygotować ocenę zakresu i uzgodnić kolejne kroki.</p></div><div><button class="button light quote" type="button">Otwórz formularz ze zdjęciami</button><a class="text-link light-link" href="https://wa.me/48570933114?text={quote('Dzień dobry, interesuje mnie usługa MSW: '+p['label']+'.')}" target="_blank" rel="noopener">Napisz na WhatsApp</a><p class="small">Wysłanie zgłoszenia nie oznacza potwierdzenia terminu ani ceny.</p></div></section>'
 prep='<ul class="checks">'+''.join('<li>'+E(v)+'</li>' for v in p['prep'])+'</ul>'
 faq=[('Czy to usługi Mobilnego Serwisu Warszawa?','Tak. Ten portal przedstawia ofertę Mobilnego Serwisu Warszawa (MSW). Zgłoszenia trafiają do wspólnego formularza naszej firmy, a zakres wizyty ustalamy bezpośrednio z klientem.'),('Gdzie realizujecie zlecenia?','Podstawowy obszar to Warszawa i okolice do około 80 km. Konkretny adres, warunki dojazdu i dostępność potwierdzamy przy przyjęciu zgłoszenia.'),('Czy zdjęcie wystarczy do ustalenia ceny?','Zdjęcia pomagają ocenić zakres i przygotować wizytę. Przy ukrytej usterce potrzebne mogą być oględziny lub diagnostyka. Cenę i ewentualne części uzgadniamy przed wykonaniem pracy.'),('Jak szybko przyjedzie serwis?','Podaj lokalizację i pilność. Termin potwierdzimy po kwalifikacji zgłoszenia i sprawdzeniu dostępności. Nie podajemy czasu dojazdu bez potwierdzenia konkretnej wizyty.')]
 faqhtml='<div class="faq">'+''.join(f'<details><summary>{E(q)}</summary><p>{E(a)}</p></details>' for q,a in faq)+'</div>'
 hero=f'<section class="hero"><div class="hero-copy"><span class="eyebrow">{E(p["tag"])}</span><h1>{E(p["title"])}</h1><p class="lead">{E(p["intro"])}</p><div class="actions"><button class="button quote" type="button">Opisz usterkę</button><a class="button secondary" href="#zakres">Zobacz usługi</a></div><p class="micro">Warszawa i okolice do 80 km · Termin i zakres potwierdzamy indywidualnie</p></div><figure class="hero-image"><img src="/assets/hero.webp" width="1536" height="1024" alt="{E(p["image_alt"])}" fetchpriority="high"><figcaption>Ilustracja wygenerowana do portalu. Nie jest zdjęciem realizacji MSW.</figcaption><div class="image-label">MSW <span>{E(p["focus"])}</span></div></figure></section>'
 home=hero+f'<section class="trust-row"><div><strong>Jedna firma</strong><span>Mobilny Serwis Warszawa</span></div><div><strong>Z dojazdem</strong><span>Do domu, lokalu i firmy</span></div><div><strong>Jasny zakres</strong><span>Ustalenia przed pracą</span></div></section><section id="zakres"><div class="section-heading"><div><span class="eyebrow">Nasze usługi</span><h2>{E(p["promise"])}</h2></div><p>{E(p["detail"])}</p></div>'+cards(p['services'],'uslugi')+'</section>'+cta()+f'<section class="split"><div><span class="eyebrow">Wizyta zaczyna się od informacji</span><h2>Przygotuj zgłoszenie, które mówi więcej.</h2><p>Krótki opis i właściwe zdjęcia pomagają sprawdzić, jakie narzędzia, części i warunki będą potrzebne. Nie musisz rozpoznawać usterki samodzielnie.</p></div><div>{prep}<a class="text-link" href="/kontakt/">Kontakt z naszym serwisem</a></div></section><section><div class="section-heading"><div><span class="eyebrow">Przed wizytą</span><h2>Praktyczne poradniki dla klienta</h2></div><p>Wyjaśniamy objawy i przygotowanie do serwisu. Czynności techniczne zostaw osobie przygotowanej do ich wykonania.</p></div>'+cards(p['guides'],'poradniki')+'</section><section class="search-section"><label for="service-search">Znajdź temat w tym portalu</label><input id="service-search" type="search" placeholder="Wpisz objaw lub nazwę usługi" autocomplete="off"><p id="search-count" class="small" aria-live="polite">Wyszukiwarka filtruje powyższe usługi i poradniki.</p></section><section class="split"><div><span class="eyebrow">Pytania klientów</span><h2>Przed wysłaniem zgłoszenia</h2></div>'+faqhtml+'</section>'
 add('',p['title']+' | MSW',p['intro'][:158],home,'home',faq)
 add('uslugi',p['label']+' — zakres usług MSW',p['promise'],f'<p class="lead">{E(p["intro"])}</p>'+cards(p['services'],'uslugi')+cta())
 add('poradniki','Poradniki: '+p['label'].lower()+' | MSW','Objawy, przygotowanie do wizyty i informacje potrzebne do zgłoszenia. Poradniki MSW dla właścicieli i zarządców.',cards(p['guides'],'poradniki')+cta())
 for x in p['services']:
  slug,title,intro,scope,work,prepare,limit=x
  related_guides=p['guides'][:2]
  if key=='elektryk':
   from electric_locations import TOPICS
   match=next((t[3] for t in TOPICS if t[0]==slug),None)
   if match:related_guides=[g for g in p['guides'] if g[0]==match]
  elif key in ['spawacz','slusarz'] and slug in guide_map:
   related_guides=[g for g in p['guides'] if g[0]==guide_map[slug]]
  body=f'<p class="lead">{E(intro)}</p><div class="article-layout"><article><h2>Co sprawdzamy</h2><p>{E(scope)}</p><h2>Jak planujemy wykonanie</h2><p>{E(work)}</p><h2>Co przygotować przed wizytą</h2><p>{E(prepare)}</p><h2>Warunki i ograniczenia</h2><p>{E(limit)}</p><h2>Wycena i decyzja o pracy</h2><p>{E(p["pricing"])}</p><p>Opisz problem, lokalizację i możliwość dostępu. Przy przyjęciu uzgodnimy, co obejmuje wizyta, które części są potrzebne i czy rozpoznanie wymaga dodatkowego etapu. Rozszerzenie zakresu ustalamy z Tobą przed wykonaniem.</p></article><aside class="service-note"><span class="eyebrow">Realizuje MSW</span><h2>Nasza firma. Twoje zgłoszenie.</h2><p>{E(p["detail"])}</p><button class="button quote" type="button">Zapytaj o tę usługę</button><p class="small">Podaj nazwę usługi w opisie.</p><a href="/zasieg/">Sprawdź obszar dojazdu</a></aside></div>'+cta('Uzgodnij zakres z Mobilnym Serwisem Warszawa')+'<section><h2>Przeczytaj przed wizytą</h2>'+cards(related_guides,'poradniki')+'</section>'
  add('uslugi/'+slug,title+' Warszawa | MSW',intro,body,'service')
 for x in p['guides']:
  slug,title,intro,observe,safe,visit=x
  related_services=p['services'][:2]
  if key=='elektryk':
   match=next((t[0] for t in TOPICS if t[3]==slug),None)
   if match:related_services=[v for v in p['services'] if v[0]==match]
  elif key in ['spawacz','slusarz']:
   related_services=[v for v in p['services'] if guide_map.get(v[0])==slug] or related_services
  body=f'<article class="reading"><p class="lead">{E(intro)}</p><div class="toc"><strong>W tym poradniku</strong><a href="#obserwacje">Co warto zanotować</a><a href="#bezpieczenstwo">Przygotowanie bez ryzyka</a><a href="#wizyta">Co ustalimy z serwisem</a></div><h2 id="obserwacje">Co warto zanotować</h2><p>{E(observe)}</p><h2 id="bezpieczenstwo">Przygotowanie bez ryzyka</h2><p>{E(safe)}</p><h2 id="wizyta">Co ustalimy z serwisem</h2><p>{E(visit)}</p><h2>Gotowe do zgłoszenia</h2>{prep}<p>W formularzu podaj także lokalizację, możliwość wejścia na obiekt i oczekiwany termin. Nie publikuj danych dostępu, kodów, kluczy ani dokumentów w otwartych komentarzach. Informacje potrzebne do realizacji przekaż prywatnie.</p><p class="byline">Opracowanie: Mobilny Serwis Warszawa · {E('11 grudnia 2026' if covered else '10 grudnia 2026')}</p></article>'+cta('Prześlij objaw do MSW')+'<section><h2>Powiązane usługi</h2>'+cards(related_services,'uslugi')+'</section>'
  add('poradniki/'+slug,title+' | MSW',intro,body,'article')
 add('cennik','Cennik i zasady wyceny — '+p['label']+' MSW','Jak ustalamy koszt wizyty, diagnostyki, robocizny i części w Mobilnym Serwisie Warszawa.',f'<p class="lead">{E(p["pricing"])}</p><section class="split"><div><h2>Co składa się na koszt</h2><p>Przed przyjęciem ustalamy adres, objaw, dostęp i przewidywany zakres. Oddzielamy dojazd, rozpoznanie, uzgodnioną robociznę oraz części. Jeśli podczas oględzin ujawni się inny problem, omawiamy zmianę przed pracą.</p><p>Kwota początkowa, jeśli została wskazana dla usługi, dotyczy podstawowego wariantu. Nie stanowi ceny wszystkich możliwych napraw. Finalne warunki potwierdzamy w odpowiedzi na konkretne zgłoszenie.</p></div><div><h2>Co pomaga przygotować wycenę</h2>{prep}<p>Wskaż także ograniczenia dostępu i wcześniejsze ingerencje. Czas na przygotowanie stanowiska lub demontaż może wpływać na koszt bardziej niż sam rozmiar uszkodzenia.</p></div></section>'+cta('Poproś o ocenę swojego zgłoszenia'))
 add('zasieg','Warszawa i okolice — obszar dojazdu MSW','Mobilny Serwis Warszawa: Warszawa i okolice do około 80 km. Dojazd i termin potwierdzamy dla konkretnego adresu.',f'<p class="lead">Pracujemy mobilnie w Warszawie i okolicach do około 80 km. To obszar dojazdu, a nie lista naszych oddziałów. Konkretną wizytę potwierdzamy po sprawdzeniu adresu, zakresu i dostępności.</p><section class="split"><div><h2>Warszawa</h2><p>Przyjmujemy zgłoszenia między innymi z Wilanowa, Mokotowa, Ursynowa, Woli, Śródmieścia, Bielan, Bemowa i obu części Pragi. Podaj dzielnicę, ulicę i warunki wejścia na obiekt w prywatnym zgłoszeniu.</p><h2>Okolice stolicy</h2><p>Zgłoś lokalizację w Konstancinie-Jeziornie, Piasecznie, Pruszkowie, Łomiankach, Legionowie, Jabłonnie, Markach, Ząbkach lub innej miejscowości pod Warszawą. Możliwość dojazdu ustalamy według rzeczywistej trasy i wymagań pracy.</p></div><div><h2>Dostęp ma znaczenie</h2><p>Poinformuj o szlabanie, strefie dostaw, garażu podziemnym i wymaganej przepustce. Przy obiekcie firmowym wskaż osobę uprawnioną do udostępnienia miejsca i akceptacji zakresu.</p><h2>Termin wizyty</h2><p>Wiadomość w formularzu nie rezerwuje automatycznie przyjazdu. Odpowiemy z ustaleniami dotyczącymi kwalifikacji zgłoszenia, możliwego terminu i warunków dojazdu.</p></div></section>'+cta())
 add('o-msw','Mobilny Serwis Warszawa — nasza firma','MSW świadczy mobilne usługi techniczne dla domów, apartamentów, firm i obiektów w Warszawie oraz okolicach.',f'<p class="lead">Jesteśmy Mobilnym Serwisem Warszawa — MSW. Ten portal to tematyczna prezentacja naszej usługi: {E(p["label"].lower())}. Łączy nas jedna firma i wspólny sposób przyjmowania zgłoszeń.</p><section class="split"><div><h2>Od objawu do konkretnego zakresu</h2><p>{E(p["detail"])}</p><p>Obsługujemy właścicieli domów i mieszkań, zarządców oraz firmy. Przy każdym zgłoszeniu potrzebujemy informacji, które pozwalają ocenić zadanie bez udawania, że diagnoza jest gotowa przed obejrzeniem usterki.</p></div><div><h2>Jak współpracujemy</h2><p>Najpierw opis i zdjęcia, potem kwalifikacja oraz uzgodnienie wizyty. Zakres, koszt i dodatkowe części omawiamy przed wykonaniem. Po pracy przekazujemy ustalenia dotyczące dalszego użytkowania albo potrzebnych czynności.</p><p>{E(p["boundary"])}</p></div></section><p>Główny portal firmy: <a href="{MAIN}/">mobilny-serwis-warszawa.pl</a>. Grafika w tym portalu jest ilustracją wygenerowaną do jego opracowania; nie przedstawia udokumentowanej realizacji.</p>'+cta())
 add('kontakt','Kontakt — '+p['label']+' | Mobilny Serwis Warszawa','Zgłoś usterkę MSW przez formularz ze zdjęciami, WhatsApp lub telefon. Warszawa i okolice.',f'<p class="lead">Skontaktuj się bezpośrednio z Mobilnym Serwisem Warszawa. Podaj usługę, lokalizację i objaw. Uzgodnimy zakres oraz możliwość wizyty.</p><div class="contact-grid"><a class="contact-card" href="tel:+48570933114"><span>Telefon MSW</span><strong>570 933 114</strong><p>Zadzwoń i opisz sprawę.</p></a><a class="contact-card" href="https://wa.me/48570933114?text={quote("Dzień dobry, zgłaszam usługę: "+p["label"])}" target="_blank" rel="noopener"><span>Wiadomość</span><strong>WhatsApp</strong><p>Prześlij opis i lokalizację.</p></a><button type="button" class="contact-card quote"><span>Centralne zgłoszenie</span><strong>Formularz ze zdjęciami</strong><p>Dodaj do trzech fotografii.</p></button></div><section class="split"><div><h2>Co przygotować</h2>{prep}</div><div><h2>Potwierdzenie wizyty</h2><p>Formularz zbiera zgłoszenie. Przyjazd, cena i dostępność wymagają potwierdzenia przez MSW. Jeśli sytuacja zagraża zdrowiu lub życiu, najpierw wezwij odpowiednie służby ratunkowe.</p><a href="/informacje-o-danych/">Informacje o danych i formularzu</a></div></section>'+cta())
 add('informacje-o-danych','Informacje o danych i formularzu | MSW','Jak działa formularz MSW, jakie dane przekazujesz i gdzie znaleźć informacje dotyczące zgłoszenia.',f'<article class="reading"><p class="lead">Portal przedstawia ofertę Mobilnego Serwisu Warszawa, firmy Konrada Wiśniewskiego. Formularz zgłoszeń otwiera się w centralnym serwisie MSW, odrębnym od tej statycznej strony.</p><h2>Dane zgłoszenia</h2><p>W formularzu przekazujesz dane kontaktowe, opis problemu, miejsce realizacji i dobrowolnie zdjęcia. Są potrzebne do obsługi zapytania, przygotowania oferty i uzgodnienia zlecenia. Nie dołączaj dokumentów tożsamości, kodów alarmu i innych zbędnych informacji.</p><h2>Gdzie wysyłane są informacje</h2><p>Zgłoszenie jest obsługiwane w centralnym formularzu MSW oraz połączonym systemie obsługi klientów. Przed wysłaniem zapoznaj się z aktualną informacją i wymaganymi zgodami wyświetlonymi w formularzu. Źródłem zgłoszenia może być adres tego portalu.</p><h2>Formularz i kanały zewnętrzne</h2><p>Wspólny skrypt formularza korzysta z pamięci sesji przeglądarki do zapamiętania wyświetlenia okna. Link WhatsApp otwiera zewnętrzną usługę, której zasady również mają zastosowanie. Ta strona nie dodaje własnych narzędzi reklamowych ani analitycznych.</p><h2>Kontakt w sprawie danych</h2><p>Jeżeli chcesz zapytać o swoje zgłoszenie, sprostować dane lub uzyskać informacje o ich przetwarzaniu, skontaktuj się z MSW przez <a href="/kontakt/">stronę kontaktową</a> i wskaż, którego zapytania dotyczy sprawa. Nie wysyłaj w tym celu ponownie całej dokumentacji technicznej.</p><p><a href="{FORM}/?source={quote(origin.split("//")[1])}">Otwórz aktualny centralny formularz MSW</a></p></article>')
 if covered:
  add_location_pages(add,cta,out)
  for path in ['', 'zasieg']:
   title,desc,body,kind,faqs=pages[path]
   if not path:
    marker='<section id="zakres">';body=body.replace(marker,teaser()+marker,1)
   else:body=teaser()+body
   pages[path]=(title,desc,body,kind,faqs)
 for slug,(title,desc,body,kind,faqs) in pages.items():
  url=origin+('/'+slug+'/' if slug else '/')
  desc=desc[:159]
  heading='' if kind=='home' else f'<div class="page-title"><span class="eyebrow">{E(p["label"])} · Mobilny Serwis Warszawa</span><h1>{E(title.split(" | MSW")[0])}</h1></div>'
  breadcrumb='' if not slug else '<nav class="breadcrumbs" aria-label="Ścieżka strony"><a href="/">MSW '+E(p['label'])+'</a><span>/</span><span>'+E(title.split(' | MSW')[0])+'</span></nav>'
  if kind=='local':
   section=slug.split('/')[0]
   breadcrumb='<nav class="breadcrumbs" aria-label="Ścieżka strony"><a href="/">MSW '+E(p['label'])+'</a><span>/</span><a href="/'+section+'/">'+('Dzielnice Warszawy' if section=='warszawa' else 'Okolice Warszawy')+'</a><span>/</span><span>'+E(title.split(' | MSW')[0])+'</span></nav>'
  schema=[{'@context':'https://schema.org','@type':'WebPage','name':title,'url':url,'description':desc,'inLanguage':'pl-PL','publisher':{'@type':'Organization','name':'Mobilny Serwis Warszawa','url':MAIN+'/'}}]
  if kind=='service':schema.append({'@context':'https://schema.org','@type':'Service','name':title,'url':url,'provider':{'@type':'Organization','name':'Mobilny Serwis Warszawa','url':MAIN+'/'},'areaServed':{'@type':'City','name':'Warszawa'}})
  if kind=='local':schema.append(local_schema(slug,origin))
  if kind=='article':schema.append({'@context':'https://schema.org','@type':'Article','headline':title,'datePublished':DATE if not covered or any('poradniki/'+g[0]==slug for g in PORTALS[key]['guides']) else page_date,'dateModified':page_date,'image':origin+'/assets/hero.webp','author':{'@type':'Organization','name':'Mobilny Serwis Warszawa','url':MAIN+'/'},'mainEntityOfPage':url})
  if faqs:schema.append({'@context':'https://schema.org','@type':'FAQPage','mainEntity':[{'@type':'Question','name':q,'acceptedAnswer':{'@type':'Answer','text':a}} for q,a in faqs]})
  tokenmeta=f'<meta name="google-site-verification" content="{E(token)}">' if token else ''
  social=f'<meta property="og:type" content="{"article" if kind=="article" else "website"}"><meta property="og:locale" content="pl_PL"><meta property="og:title" content="{E(title)}"><meta property="og:description" content="{E(desc)}"><meta property="og:url" content="{E(url)}"><meta property="og:image" content="{origin}/assets/hero.webp"><meta name="twitter:card" content="summary_large_image">'
  text=f'''<!doctype html><html lang="pl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{E(title)}</title><meta name="description" content="{E(desc)}"><meta name="robots" content="index,follow,max-image-preview:large"><link rel="canonical" href="{E(url)}">{tokenmeta}{social}<meta name="theme-color" content="#c42032"><link rel="icon" href="/favicon.svg" type="image/svg+xml"><link rel="stylesheet" href="/assets/site.css"><script type="application/ld+json">{json.dumps(schema,ensure_ascii=False).replace('</','< /')}</script></head><body class="theme-{p['theme']}{' has-coverage' if covered else ''}"><a class="skip" href="#main">Przejdź do treści</a><header><div class="header-inner"><a class="brand" href="/" aria-label="MSW {E(p['label'])} — strona główna"><strong>MSW<span>•</span></strong><span>Mobilny Serwis Warszawa<small>{E(p['label'])}</small></span></a><button class="menu-toggle" aria-expanded="false" aria-controls="main-nav" type="button">Menu</button><nav id="main-nav" aria-label="Nawigacja główna"><details class="nav-services"><summary>Usługi</summary><div>{''.join(f'<a href="/uslugi/{E(x[0])}/">{E(x[1])}</a>' for x in p['services'])}</div></details><a href="/poradniki/">Poradniki</a><a href="/cennik/">Wycena</a><a href="/zasieg/">{E("Dzielnice i okolice" if covered else "Dojazd")}</a><a href="/kontakt/">Kontakt</a><button class="button quote" type="button">Zgłoś usterkę</button></nav></div></header><main id="main" class="container">{breadcrumb}{heading}{body}</main><footer><div class="container footer-inner"><div><a class="footer-brand" href="/">Mobilny Serwis Warszawa</a><p>{E(p['label'])} z dojazdem. Warszawa i okolice.</p></div><nav aria-label="Stopka"><a href="/o-msw/">O MSW</a><a href="/uslugi/">Zakres usług</a><a href="/kontakt/">Kontakt</a><a href="/informacje-o-danych/">Informacje o danych</a><a href="/sitemap.xml">Mapa witryny</a></nav><p class="small">© 2026 MSW. Grafika jest ilustracją, nie fotografią wykonanej pracy. Dostępność i warunki zlecenia potwierdzamy indywidualnie.</p></div></footer><script defer src="/assets/site.js"></script><script defer src="{FORM}/api/intake/embed"></script></body></html>'''
  target=out/slug/'index.html';target.parent.mkdir(parents=True,exist_ok=True);target.write_text(text)
 (out/'robots.txt').write_text('User-agent: *\nAllow: /\nSitemap: '+origin+'/sitemap.xml\n')
 (out/'sitemap.xml').write_text('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'+''.join('<url><loc>'+escape(origin+('/'+s+'/' if s else '/'))+'</loc><lastmod>'+page_date+'</lastmod></url>' for s in pages)+'</urlset>')
 (out/'404.html').write_text('<!doctype html><html lang="pl"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>Nie ma takiej strony | MSW</title><link rel="stylesheet" href="/assets/site.css"><main class="container page-title"><h1>Ten adres nie prowadzi do strony.</h1><p>Wybierz usługę w portalu Mobilnego Serwisu Warszawa.</p><a class="button" href="/">Przejdź do strony głównej</a></main></html>')
 (out/'favicon.svg').write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="12" fill="#c42032"/><text x="32" y="40" text-anchor="middle" fill="white" font-family="Arial" font-weight="bold" font-size="25">MSW</text></svg>')
 for filename in verification.get('files',[]):
  if filename.startswith('google') and filename.endswith('.html') and '/' not in filename:(out/filename).write_text('google-site-verification: '+filename)
 manifest={'key':key,'origin':origin,'name':p['name'],'pages':[{'path':'/'+s+'/' if s else '/','title':v[0],'type':v[3]} for s,v in pages.items()],'images':[{'path':'/assets/hero.webp','kind':'AI editorial illustration','not_a_real_job_photo':True}],'verification_present':bool(token)}
 if covered:
  manifest['images'].append({'path':'/assets/'+extra_image,'kind':'AI editorial illustration','not_a_real_job_photo':True})
  manifest['coverage']={'districts':18,'towns':len(coverage.by_path)-18 if key in ['spawacz','slusarz'] else 200,'updated':'2026-12-11','source':'PRNG / ZDM MSI'}
 manifest['verification_present']=bool(token or verification.get('files'))
 (out/'content-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
 print(json.dumps({'key':key,'origin':origin,'pages':len(pages),'output':str(out)},ensure_ascii=False))

if __name__=='__main__':
 for k in (sys.argv[1:] or list(PORTALS)):build(k)
