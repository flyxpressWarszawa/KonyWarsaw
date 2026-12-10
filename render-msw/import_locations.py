"""Freeze a reviewed local coverage dataset from the official PRNG WFS and ZDM MSI.

Usage: python3 render-msw/import_locations.py /path/to/geo-source
The production build reads locations.json and never downloads external data.
"""
import hashlib, html, json, math, re, sys, unicodedata
from pathlib import Path
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
CENTRE = (52.229676, 21.012229)  # Reference point in central Warsaw, not an MSW office.
PRNG = 'https://www.geoportal.gov.pl/pl/dane/panstwowy-rejestr-nazw-geograficznych-prng/'
WFS = 'https://mapy.geoportal.gov.pl/wss/service/PZGiK/PRNG/WFS/GeographicalNames'
DISTRICTS = ['Bemowo','Białołęka','Bielany','Mokotów','Ochota','Praga-Południe',
             'Praga-Północ','Rembertów','Śródmieście','Targówek','Ursus','Ursynów',
             'Wawer','Wesoła','Wilanów','Włochy','Wola','Żoliborz']
PRIORITY = '''Jabłonna|Chotomów|Skierdy|Rajszew|Janówek Pierwszy|Łajski|Łomianki Dolne|
Dąbrowa Chotomowska|Zegrze|Zegrze Południowe|Nieporęt|Białobrzegi|Beniaminów|
Rembelszczyzna|Michałów-Grabina|Stanisławów Pierwszy|Stanisławów Drugi|Kąty Węgierskie|
Wieliszew|Skrzeszew|Olszewnica Nowa|Olszewnica Stara|Józefosław|Julianów|Mysiadło|
Nowa Iwiczna|Stara Iwiczna|Lesznowola|Łazy|Magdalenka|Sękocin Nowy|Sękocin Stary|
Słomin|Janczewice|Nowa Wola|Zgorzała|Zamienie|Dawidy|Dawidy Bankowe|Raszyn|Rybie|
Falenty|Falenty Nowe|Falenty Duże|Janki|Sękocin-Las|Wypędy|Pęcice|Pęcice Małe|
Komorów|Michałowice|Michałowice-Wieś|Reguły|Opacz-Kolonia|Opacz Mała|Granica|
Nowa Wieś|Otrębusy|Kanie|Parzniew|Moszna|Wolica|Bronisze|Jawczyce|Macierzysz|Mory|
Ołtarzew|Płochocin|Duchnice|Umiastów|Koprki|Szeligi|Stare Babice|Nowe Babice|Klaudyn|
Mościska|Lipków|Izabelin C|Izabelin B|Laski|Truskaw|Hornówek|Mariew|Koczargi Stare|
Koczargi Nowe|Borzęcin Duży|Borzęcin Mały|Wierzbin|Zaborów|Leszno|Łubiec|
Długa Szlachecka|Długa Kościelna|Zakręt|Wiązowna|Majdan|Duchnów|Góraszka|Izabela|
Kąck|Emów|Glinianka|Malcanów|Radiówek|Stefanówka|Żanęcin|Celestynów|Kołbiel|
Otwock Wielki|Brzezinka|Słupno|Czarna|Nadma|Ciemne|Nowy Janków|Stary Janków|
Mostówka|Duczki|Zagościniec|Lipinki|Klembów|Ostrówek|Pasek|Dobczyn|Stare Załubice|
Nowe Załubice|Arciechów|Borki|Kierszek|Bielawa|Habdzin|Łęg|Opacz|Obórki|Obory|
Cięciszew|Słomczyn|Czarnów|Chylice|Chyliczki|Baniocha|Solec|Łubna|Kąty|Szymanów|
Jazgarzew|Wólka Kozodawska|Zalesie Górne|Piskórka|Jastrzębie|Zawodne|Prażmów|
Ustanów|Gabryelin|Łoś|Bobrowiec|Gołków|Wola Gołkowska|Robercin|Głosków|Złotokłos|
Krupia Wólka|Henryków-Urocze|Nadarzyn|Kajetany|Rusiec|Stara Wieś|Strzeniówka|
Młochów|Walendów|Rozalin|Żółwin|Owczarnia|Książenice|Siestrzeń|Adamowizna'''

def slug(value):
    value = value.lower().replace('ł','l')
    return re.sub(r'[^a-z0-9]+','-',unicodedata.normalize('NFKD',value).encode('ascii','ignore').decode()).strip('-')

def distance(a,b):
    lat1,lon1,lat2,lon2 = map(math.radians, (*a,*b))
    h=math.sin((lat2-lat1)/2)**2+math.cos(lat1)*math.cos(lat2)*math.sin((lon2-lon1)/2)**2
    return 6371*2*math.asin(math.sqrt(h))

def main(folder):
    folder=Path(folder); source=folder/'warsaw-prng.gml'
    root=ET.parse(source).getroot()
    assert root.attrib['numberMatched']==root.attrib['numberReturned'], 'Incomplete WFS response'
    all_places=[]
    for member in root.findall('.//{*}member'):
        item=list(member)[0]
        p={x.tag.rsplit('}',1)[-1]:x.text or '' for x in item}
        lat,lon=map(float,item.find('.//{*}pos').text.split())
        all_places.append(dict(name=p['NAZWAGLOWNA'],kind=p['RODZAJOBIEKTU'],
            commune=p['GMINA'].split('-gmina')[0],commune_type=p['GMINA'].split('-gmina')[-1].strip(),
            county=p['POWIAT'],region=p['WOJEWODZTWO'],commune_id=p['IDENTYFIKATORGMINY'],
            prng_id=p['IDENTYFIKATORPRNG'],simc=p['IDENTYFIKATORSIMC'],lat=lat,lon=lon,
            centre_km=round(distance(CENTRE,(lat,lon)),1),feature_id=item.attrib['{http://www.opengis.net/gml/3.2}id']))
    candidates=[p for p in all_places if p['kind'] in ['miasto','wieś'] and p['county']!='Warszawa'
                and p['region']=='mazowieckie' and p['centre_km']<=55]
    # Keep one nearest independent locality for each name; no city quarters or duplicate place names.
    by_name={}
    for p in sorted(candidates,key=lambda x:x['centre_km']):by_name.setdefault(p['name'],p)
    priority={x.strip() for x in PRIORITY.replace('\n','').split('|') if x.strip()}
    chosen={n:p for n,p in by_name.items() if p['kind']=='miasto' and p['centre_km']<=45}
    ordered=sorted((p for n,p in by_name.items() if n in priority and n not in chosen),key=lambda p:p['centre_km'])
    ordered+=sorted((p for n,p in by_name.items() if n not in priority and n not in chosen),key=lambda p:p['centre_km'])
    for p in ordered:
        if len(chosen)==200:break
        chosen[p['name']]=p
    towns=sorted(chosen.values(),key=lambda p:(p['centre_km'],p['name']))
    for p in towns:p.update(slug=slug(p['name']),path='/okolice-warszawy/'+slug(p['name'])+'/',category='town',source=PRNG)
    districts=[]
    for d in json.loads((folder/'district-texts.json').read_text()):
        name=d['title'].removeprefix('Dzielnica ').split(' - ZDM')[0]
        assert name in DISTRICTS
        rows=[p for p in all_places if p['name']==name and p['county']=='Warszawa']
        assert len(rows)==1,(name,rows)
        p=rows[0].copy()
        areas=[re.sub(r'\s+',' ',n).strip().title() for n in re.findall(r'\bObszar\s*[„"]([^”„"]+)[”„"]',d['text'])]
        assert len(areas)>=2,(name,areas)
        p.update(category='district',slug=slug(name),path='/warszawa/'+slug(name)+'/',
                 areas=list(dict.fromkeys(areas)),source=d['url'])
        districts.append(p)
    assert len(districts)==18 and set(p['name'] for p in districts)==set(DISTRICTS)
    assert len(towns)==200 and len({p['slug'] for p in towns})==200
    data={'updated':'2026-12-11','reference_point':{'lat':CENTRE[0],'lon':CENTRE[1],
        'description':'Punkt odniesienia w centrum Warszawy; nie siedziba MSW. Odległości w linii prostej, nie drogowe.'},
        'provenance':{'prng':PRNG,'wfs':WFS,'wfs_parameters':{'SERVICE':'WFS','VERSION':'2.0.0','REQUEST':'GetFeature',
        'TYPENAMES':'ms:M1_UrzedoweNazwyMiejscowosci','COUNT':10000,'SRSNAME':'urn:ogc:def:crs:EPSG::4326',
        'BBOX':'51.7,20.1,52.8,21.9,urn:ogc:def:crs:EPSG::4326'},
        'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'source_features':len(all_places),
        'selection':'All independent towns within 45 km, then nearest reviewed priority villages; unique names. Warsaw quarters excluded.',
        'districts':'https://zdm.waw.pl/miejski-system-informacji/obszary-msi/'},'districts':districts,'towns':towns}
    (HERE/'locations.json').write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'districts':len(districts),'towns':len(towns),'cities':sum(p['kind']=='miasto' for p in towns),
                     'max_centre_km':max(p['centre_km'] for p in towns),'communes':len({p['commune_id'] for p in towns})},ensure_ascii=False))
    print('Nearest:',', '.join(p['name'] for p in towns[:25]))
    print('Priority names absent from source:',sorted(priority-set(by_name)))

if __name__=='__main__':main(sys.argv[1])
