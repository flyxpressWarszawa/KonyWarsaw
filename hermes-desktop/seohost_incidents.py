"""Two owner-approved SEOHOST incidents. No generic filesystem, shell or log export."""
import asyncio, json, re
from collections import Counter
from html.parser import HTMLParser
from aiohttp import ClientSession, ClientTimeout, BasicAuth

HOST='https://h105.seohost.pl:2222'
ACCOUNT='srv130988'
DOMAINS=('serwis-ups.com.pl','serwisurzadzenchlodniczych.pl')
PLUGINS=('msw-portal-combo','msw-satellite-intake','msw-intake-static-link')
PRIVATE='private/msw-hermes-repair'
LIMIT=524288

class Blocked(Exception):
    pass

class Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts=[]
    def handle_data(self,data):
        self.parts.append(data)
    def handle_starttag(self,tag,attrs):
        if tag in ('br','tr','p','pre','div'):self.parts.append('\n')
    def handle_endtag(self,tag):
        if tag in ('tr','p','pre','div'):self.parts.append('\n')

def classify(domain,before,after):
    """Only newly observed fatal lines, exact path under the known portal."""
    if domain not in DOMAINS:return {'reason':'domain_refused'}
    old=Counter(before.splitlines())
    fresh=[]
    for line in after.splitlines():
        if old[line]:old[line]-=1
        else:fresh.append(line)
    found=[]
    reasons=set()
    for line in fresh:
        if not re.search(r'PHP Fatal error|PHP Parse error',line,re.I):continue
        if re.search(r'Allowed memory size|Maximum execution time|No space left|Disk quota',line,re.I):
            reasons.add('resource_error');continue
        # The reported fatal location must be the plugin, not merely a stack frame.
        m=re.search(r'\b(?:in|thrown in)\s+/home/srv130988/domains/'+re.escape(domain)+
                    r'/public_html/wp-content/plugins/([a-z0-9-]+)/[^\s<>]+\.php(?:\s+on line\s+\d+|:\d+)',line,re.I)
        if m and m.group(1) in PLUGINS:found.append(m.group(1))
        else:reasons.add('other_php_fatal')
    if len(set(found))==1 and not reasons:return {'reason':'fresh_plugin_fatal','plugin':found[0]}
    if reasons:return {'reason':','.join(sorted(reasons))}
    return {'reason':'ambiguous_plugin_fatal' if found else 'no_new_fatal'}

async def run(secret,repair=False):
    if not secret:return {'state':'not_configured'}
    result={}
    async with ClientSession(timeout=ClientTimeout(total=12),trust_env=False,
                             auth=BasicAuth(ACCOUNT,secret)) as da, ClientSession(timeout=ClientTimeout(total=12),trust_env=False) as public:
        async def bounded(response):
            raw=bytearray()
            async for c in response.content.iter_chunked(8192):
                raw.extend(c)
                if len(raw)>LIMIT:raise Blocked('response_limit')
            return bytes(raw)
        async def stat(path):
            async with da.get(HOST+'/api/filemanager/stat',params={'path':path},allow_redirects=False) as r:
                if r.status==404:return None
                if r.status!=200:raise Blocked('stat_http_'+str(r.status))
                obj=json.loads(await bounded(r))
                i=obj.get('info',{})
                if obj.get('canonicalPath','').strip('/')!=path or i.get('name')!=path.rsplit('/',1)[-1] or i.get('symlink') is not False or i.get('type') not in ('dir','file'):
                    raise Blocked('metadata_unverified')
                return i['type']
        async def check_dir(path):
            parts=path.split('/')
            for n in range(1,len(parts)+1):
                if await stat('/'.join(parts[:n]))!='dir':raise Blocked('directory_missing')
        async def post(action,body):
            async with da.post(HOST+'/api/filemanager-actions/'+action,json=body,allow_redirects=False) as r:
                if r.status not in (200,201,204):raise Blocked('write_http_'+str(r.status))
        async def log(domain):
            async with da.get(HOST+'/CMD_SHOW_LOG',params={'domain':domain,'type':'error','lines':'50'},allow_redirects=False) as r:
                if r.status!=200:raise Blocked('log_http_'+str(r.status))
                raw=(await bounded(r)).decode('utf-8','replace')
                if 'name="password"' in raw.lower() or 'name="username"' in raw.lower():raise Blocked('log_login_page')
                if '<html' in raw.lower() or '<pre' in raw.lower():
                    parser=Text();parser.feed(raw);raw=''.join(parser.parts)
                return raw
        async def http(domain):
            async with public.get('https://'+domain+'/',allow_redirects=False,headers={'Cache-Control':'no-cache'}) as r:
                # A 200 with substantial HTML is not proof of form or service health.
                if r.status!=200:return r.status,False
                data=await r.content.read(32768)
                return r.status,len(data)>1000 and b'<html' in data.lower() and b'critical error' not in data.lower()
        for domain in DOMAINS:
            out={'state':'diagnostic','write_verified':False}
            result[domain]=out
            try:
                root='domains/'+domain+'/public_html'
                try:await check_dir(root+'/wp-content/plugins');out['wordpress_directory']=True
                except Blocked as e:out['wordpress_directory']=False;out['directory_reason']=str(e)
                try:before=await log(domain)
                except Blocked as e:
                    out['http_before']=(await http(domain))[0]
                    out['state']='log_unavailable';out['reason']=str(e);continue
                out['http_before']=(await http(domain))[0]
                if out['http_before']!=500:out['state']='no_http_500';continue
                await asyncio.sleep(1)
                after=await log(domain)
                evidence=classify(domain,before,after);out.update(evidence)
                if not repair or evidence.get('reason')!='fresh_plugin_fatal' or not out['wordpress_directory']:
                    out['state']='diagnosed_no_mutation';continue
                plugin=evidence['plugin']
                live=root+'/wp-content/plugins/'+plugin
                await check_dir(live)
                await check_dir('private')
                if await stat(PRIVATE) is None:await post('mkdir',{'path':PRIVATE})
                await check_dir(PRIVATE)
                # Persistent marker prevents automatic replay after restarts, including uncertainty.
                lock=PRIVATE+'/'+domain+'--20261216'
                if await stat(lock) is not None:out['state']='previous_attempt_requires_review';continue
                backup=lock+'/'+plugin
                out['state']='write_uncertain_requires_review'
                await post('mkdir',{'path':lock})
                await check_dir(lock)
                if await stat(backup) is not None:raise Blocked('backup_occupied')
                if (await http(domain))[0]!=500:out['state']='http_changed_no_move';continue
                await post('move',{'source':live,'destination':backup,'overwrite':False})
                if await stat(live) is not None or await stat(backup)!='dir':raise Blocked('move_readback')
                out['write_verified']=True
                out['http_after'],html=await http(domain)
                if out['http_after']==200 and html:
                    out['state']='quarantined_http_restored_content_unverified';continue
                # No improvement: restore the exact original directory; never overwrite.
                if await stat(live) is not None:raise Blocked('rollback_occupied')
                await post('move',{'source':backup,'destination':live,'overwrite':False})
                if await stat(live)!='dir' or await stat(backup) is not None:raise Blocked('rollback_readback')
                out['state']='rolled_back_no_improvement'
            except Blocked as e:
                if out['state']!='write_uncertain_requires_review':out['state']='blocked'
                out['reason']=str(e)
            except Exception:
                if out['state']!='write_uncertain_requires_review':out['state']='blocked'
                out['reason']='network_or_invalid_response'
    return result

def self_test():
    d=DOMAINS[0]
    line='PHP Fatal error: Uncaught Error in /home/srv130988/domains/'+d+'/public_html/wp-content/plugins/msw-portal-combo/a.php on line 21'
    assert classify(d,'',line)=={'reason':'fresh_plugin_fatal','plugin':'msw-portal-combo'}
    assert classify(d,line,line)['reason']=='no_new_fatal'
    assert classify(d,'',line.replace('Uncaught Error','Allowed memory size'))['reason']=='resource_error'
    assert classify(d,'',line.replace(d,DOMAINS[1]))['reason']=='other_php_fatal'
    assert classify(d,'',line.replace('msw-portal-combo','jetpack'))['reason']=='other_php_fatal'
    print('SEOHOST fresh fatal evidence tests OK')
if __name__=='__main__':self_test()
