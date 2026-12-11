"""Validate the publishable output, including integrations and SEO contracts."""
import json,re,sys,os
from pathlib import Path
from html.parser import HTMLParser
from urllib.parse import urlparse,unquote
import xml.etree.ElementTree as ET
from content import PORTALS
ROOT=Path(__file__).resolve().parent
class Document(HTMLParser):
 def __init__(self):super().__init__();self.tags=[];self.scripts=[];self._json=False
 def handle_starttag(self,t,a):
  d=dict(a);self.tags.append((t,d))
  if t=='script' and d.get('type')=='application/ld+json':self._json=True
 def handle_data(self,d):
  if self._json and d.strip():self.scripts.append(json.loads(d))
 def handle_endtag(self,t):
  if t=='script':self._json=False
errors=[];results=[];titles=set()
for key in (sys.argv[1:] or PORTALS):
 p=PORTALS[key]
 out=Path(os.environ.get('MSW_BUILD_ROOT',str(ROOT/'public')))/key;m=json.loads((out/'content-manifest.json').read_text());origin=m['origin']
 locs=[x.text for x in ET.parse(out/'sitemap.xml').findall('.//{*}loc')]
 expected=269 if key in ['spawacz','slusarz'] else (249 if key=='elektryk' else 17)
 assert len(locs)==expected and len(set(locs))==expected
 if key in ['elektryk','spawacz','slusarz']:
  assert sum(p['path'].startswith('/warszawa/') and p['path']!='/warszawa/' for p in m['pages'])==18
  assert sum(p['path'].startswith('/okolice-warszawy/') and p['path']!='/okolice-warszawy/' for p in m['pages'])==(220 if key in ['spawacz','slusarz'] else 200)
 assert (out/'robots.txt').read_text().endswith(origin+'/sitemap.xml\n')
 for page in m['pages']:
  path=page['path'];f=out/path.lstrip('/')/'index.html';s=f.read_text();d=Document();d.feed(s)
  h1=sum(1 for t,a in d.tags if t=='h1')
  if h1!=1:errors.append(str(f)+': h1 count '+str(h1))
  canon=[a['href'] for t,a in d.tags if t=='link' and a.get('rel')=='canonical']
  if canon!=[origin+path]:errors.append(str(f)+': canonical')
  scripts=[a.get('src') for t,a in d.tags if t=='script' and a.get('src','').endswith('/api/intake/embed')]
  if len(scripts)!=1:errors.append(str(f)+': central form count')
  if path!='/kontakt/' and ('tel:' in s or '570 933 114' in s):errors.append(str(f)+': telephone outside contact')
  if origin+path not in locs:errors.append(str(f)+': missing sitemap entry')
  if page['title'] in titles:errors.append(str(f)+': duplicate title')
  titles.add(page['title'])
  if not d.scripts:errors.append(str(f)+': missing schema')
  for tag,a in d.tags:
   for k in ['href','src']:
    value=a.get(k,'')
    if not value.startswith('/') or value.startswith('//'):continue
    u=unquote(urlparse(value).path);dest=out/u.lstrip('/')
    if u.endswith('/'):dest=dest/'index.html'
    if not dest.exists():errors.append(str(f)+': broken '+value)
  for tag,a in d.tags:
   if tag=='a' and a.get('href','').startswith('#'):
    frag=a['href'][1:]
    if frag and not any(b.get('id')==frag for _,b in d.tags):errors.append(str(f)+': missing anchor '+frag)
  if len(re.sub('<[^>]+>',' ',s).split())<220:errors.append(str(f)+': insufficient body content')
 results.append({'portal':key,'pages':len(m['pages']),'image_bytes':(out/'assets'/'hero.webp').stat().st_size})
print(json.dumps({'results':results,'errors':errors},ensure_ascii=False,indent=2))
sys.exit(bool(errors))
