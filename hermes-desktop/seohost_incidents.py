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
        async def list_names(path):
            await check_dir(path)
            names=set();offset=0;total=None
            for _ in range(50):
                async with da.get(HOST+'/api/filemanager/list',params={'path':path,'limit':'100','offset':str(offset)},allow_redirects=False) as r:
                    if r.status!=200:raise Blocked('list_http_'+str(r.status))
                    data=json.loads(await bounded(r))
                rows=data.get('files')
                count=data.get('filesTotal')
                if data.get('canonicalPath','').strip('/')!=path or type(count) is not int or count<0 or count>5000 or data.get('filesMatched')!=count or not isinstance(rows,list) or len(rows)>100:
                    raise Blocked('listing_unverified')
                if total is None:total=count
                if count!=total:raise Blocked('listing_changed')
                for row in rows:
                    n=row.get('name')
                    if not isinstance(n,str) or not n or '/' in n or n in names:raise Blocked('listing_unverified')
                    names.add(n)
                offset+=len(rows)
                if offset==total:return names
                if not rows or offset>total:raise Blocked('listing_incomplete')
            raise Blocked('listing_limit')

        async def try_htaccess(domain,out):
            # One reversible isolation attempt only, for the confirmed HTTP-500
            # incident. Move the original outside public_html and always restore
            # unless both direct PHP and homepage are healthy AND no redirect or
            # access-control rule is lost (we restore even on improvement here).
            root='domains/'+domain+'/public_html'
            live=root+'/.htaccess'
            lock=PRIVATE+'/'+domain+'--htaccess-20261216'
            backup=lock+'/.htaccess'
            receipt={'state':'preflight','write_verified':False}
            out['htaccess_trial']=receipt
            moved=False
            try:
                await check_dir(root)
                if await stat(live)!='file':raise Blocked('htaccess_unverified')
                if (await http(domain))[0]!=500:raise Blocked('http_changed')
                await check_dir('private')
                private_names=await list_names('private')
                if 'msw-hermes-repair' not in private_names:
                    await post('mkdir',{'path':PRIVATE})
                await check_dir(PRIVATE)
                if lock.rsplit('/',1)[1] in await list_names(PRIVATE):
                    receipt['state']='previous_attempt_requires_review';return
                receipt['state']='uncertain_requires_reconciliation'
                await post('mkdir',{'path':lock})
                await check_dir(lock)
                if '.htaccess' in await list_names(lock):raise Blocked('backup_occupied')
                if (await http(domain))[0]!=500:raise Blocked('http_changed')
                # No temporary removal of access restrictions: only trial a
                # standard WP rewrite-only file, with no custom directives.
                async with da.get(HOST+'/api/filemanager/download',params={'path':live},allow_redirects=False) as r:
                    if r.status!=200:raise Blocked('download_http_'+str(r.status))
                    raw=await bounded(r)
                text=raw.decode('utf-8','strict')
                standard={'<IfModule mod_rewrite.c>','</IfModule>','RewriteEngine On','RewriteBase /',
                    'RewriteRule ^index\\.php$ - [L]','RewriteCond %{REQUEST_FILENAME} !-f',
                    'RewriteCond %{REQUEST_FILENAME} !-d','RewriteRule . /index.php [L]',
                    'RewriteRule .* - [E=HTTP_AUTHORIZATION:%{HTTP:Authorization}]'}
                if any(line.strip() not in standard for line in text.splitlines() if line.strip() and not line.lstrip().startswith('#')):
                    receipt['state']='custom_rules_preserved';return
                await post('move',{'source':live,'destination':backup,'overwrite':False})
                moved=True
                if '.htaccess' in await list_names(root) or await stat(backup)!='file':raise Blocked('move_readback')
                receipt['write_verified']=True
                receipt['http_without_htaccess'],receipt['html_without_htaccess']=await http(domain)
            except Blocked as e:
                receipt['reason']=str(e)
            except Exception:
                receipt['reason']='network_or_invalid_response'
            finally:
                if moved:
                    try:
                        if '.htaccess' in await list_names(root):raise Blocked('rollback_occupied')
                        await post('move',{'source':backup,'destination':live,'overwrite':False})
                        if await stat(live)!='file' or '.htaccess' in await list_names(lock):raise Blocked('rollback_readback')
                        receipt['state']='original_restored'
                        receipt['http_restored']=(await http(domain))[0]
                    except Exception:receipt['state']='rollback_uncertain_requires_review'
                elif receipt['state']=='preflight':receipt['state']='preflight_failed'

        async def backup_inventory(domain):
            # No account-wide restore: these archives can contain other portals,
            # mail and database credentials. Return only domain-specific metadata.
            report={'matched':[],'shared_archives':0,'unverified':0}
            try:
                names=await list_names('backups')
                for name in sorted(names):
                    if not re.fullmatch(r'[A-Za-z0-9._-]{1,200}',name) or name in ('.','..'):continue
                    archive=bool(re.search(r'\.(?:zip|tar|tar\.gz|tgz|tar\.zst)$',name,re.I))
                    match=bool(re.search(r'(?<![A-Za-z0-9])'+re.escape(domain)+r'(?![A-Za-z0-9])',name,re.I))
                    if not match:
                        if archive:report['shared_archives']+=1
                        continue
                    path='backups/'+name
                    try:
                        kind=await stat(path)
                        item={'name':name,'type':kind,'archive':archive}
                        if kind=='dir':
                            contents=await list_names(path)
                            item['has_public_html']='public_html' in contents
                            item['has_wp_content']='wp-content' in contents
                        report['matched'].append(item)
                    except Exception:report['unverified']+=1
            except Blocked as e:report['reason']=str(e)
            except Exception:report['reason']='network_or_invalid_response'
            return report

        async def index_diagnosis(domain):
            root='domains/'+domain+'/public_html'
            path=root+'/index.php'
            try:
                await check_dir(root)
                if await stat(path)!='file':return {'state':'not_confirmed'}
                async with da.get(HOST+'/api/filemanager/download',params={'path':path},allow_redirects=False) as r:
                    if r.status!=200:raise Blocked('download_http_'+str(r.status))
                    raw=(await bounded(r)).decode('utf-8','replace')
                return {'state':'read','wordpress_bootstrap':'wp-blog-header.php' in raw,
                    'php_tag':'<?php' in raw,'references_wp_load':'wp-load.php' in raw,
                    'has_html':'<html' in raw.lower()}
            except Blocked as e:return {'state':str(e)}
            except Exception:return {'state':'network_or_invalid_response'}

        async def log_categories(domain):
            try:
                raw=(await log(domain)).lower()
                patterns={'php_fatal':r'php fatal error|php parse error',
                    'php_handler':r'primary script unknown|no input file specified|failed to read fastcgi header|proxy_fcgi|premature end of script',
                    'permission':r'permission denied|access forbidden',
                    'missing_file':r'no such file or directory|failed opening required',
                    'resource':r'allowed memory size|no space left|disk quota|resource limit|maximum execution time',
                    'database':r'mysqli_sql_exception|error establishing a database connection|access denied for user',
                    'rewrite':r'invalid command|rewrite rule|rewritecond|internal redirect'}
                return {'state':'read','matches':{k:len(re.findall(p,raw)) for k,p in patterns.items()},
                    'empty':not raw.strip()}
            except Blocked as e:return {'state':str(e)}
            except Exception:return {'state':'network_or_invalid_response'}

        async def h105_recovery_layout(domain):
            # Previous host incident renamed WordPress directories. Only inventory
            # matching names; never activate quarantined files or arbitrary PHP.
            root='domains/'+domain+'/public_html'
            report={'renamed_core':{},'matching_backups':[],'htaccess_rules':{}}
            try:
                names=await list_names(root)
                for base in ('wp-admin','wp-includes','wp-content','wp-config.php','wp-load.php','wp-blog-header.php'):
                    candidates=sorted(n for n in names if re.fullmatch(re.escape(base)+r'[-_.][A-Za-z0-9_-]{1,48}',n))
                    report['renamed_core'][base]={'original_present':base in names,'candidates':candidates[:12]}
                report['core_quarantine_candidates']=sum(len(v['candidates']) for v in report['renamed_core'].values())
            except Blocked as e:report['root_error']=str(e)
            try:
                # The actual matching paths may be nested below domain/backups,
                # rather than named top-level archives.
                for folder in ('backups','domains/'+domain):
                    names=await list_names(folder)
                    for n in sorted(names):
                        if not re.fullmatch(r'[A-Za-z0-9._-]{1,180}',n) or n in ('.','..'):continue
                        if folder=='backups' and domain not in n:continue
                        if folder!='backups' and not re.search(r'backup|archive|old|restore',n,re.I):continue
                        try:
                            kind=await stat(folder+'/'+n)
                            report['matching_backups'].append({'path':folder+'/'+n,'type':kind})
                        except Blocked:continue
            except Blocked as e:report['backup_error']=str(e)
            try:
                path=root+'/.htaccess'
                await check_dir(root)
                if await stat(path)!='file':raise Blocked('htaccess_unverified')
                async with da.get(HOST+'/api/filemanager/download',params={'path':path},allow_redirects=False) as r:
                    if r.status!=200:raise Blocked('download_http_'+str(r.status))
                    raw=(await bounded(r)).decode('utf-8','replace')
                # Only rule classes, not raw directives or secret-bearing contents.
                rules=[l.strip() for l in raw.splitlines() if l.strip() and not l.lstrip().startswith('#')]
                report['htaccess_rules']={'directive_count':len(rules),
                    'deny_all':bool(re.search(r'(?im)^\s*(?:Require\s+all\s+denied|Deny\s+from\s+all)\b',raw)),
                    'filesmatch':bool(re.search(r'(?im)^\s*<FilesMatch\b',raw)),
                    'php_filter':bool(re.search(r'(?im)^\s*<FilesMatch[^\n]*(?:php|phtml|phar)',raw)),
                    'maintenance_503':bool(re.search(r'(?im)^\s*RewriteRule[^\n]*\bR=503\b',raw)),
                    'handler':bool(re.search(r'(?im)^\s*(?:SetHandler|AddHandler|RemoveHandler)\b',raw)),
                    'wp_rewrite':bool(re.search(r'(?im)^\s*RewriteRule\s+\.\s+/index\.php',raw))}
            except Blocked as e:report['htaccess_rules']={'state':str(e)}
            except Exception:report['htaccess_rules']={'state':'unverified'}
            return report

        def backup_interface(raw):
            # Inspect the authenticated UI contract, not arbitrary scripts or
            # credentials. Only the exact 6 Dec snapshot and read-action metadata
            # are returned, never cookies, tokens, full HTML or other file names.
            class UI(HTMLParser):
                def __init__(self):
                    super().__init__(convert_charrefs=True)
                    self.forms=[];self.fields=[];self.scripts=[];self.options=[]
                    self.option=None;self.label=[]
                def handle_starttag(self,tag,attrs):
                    a=dict(attrs)
                    if tag=='form':
                        self.forms.append({'method':a.get('method','get'),'action':a.get('action','').split('?')[0]})
                    elif tag in ('input','select','button'):
                        self.fields.append({'tag':tag,'name':a.get('name',''),'id':a.get('id',''),'type':a.get('type','')})
                    elif tag=='script' and a.get('src'):
                        self.scripts.append(a['src'].split('?')[0])
                    elif tag=='option':
                        self.option=a.get('value','');self.label=[]
                def handle_data(self,data):
                    if self.option is not None:self.label.append(data)
                def handle_endtag(self,tag):
                    if tag=='option' and self.option is not None:
                        name=' '.join(self.label).strip()
                        if '2026-12-06' in name and re.fullmatch(r'[A-Za-z0-9._:/ -]{1,120}',self.option):
                            self.options.append({'label':name[:80],'value':self.option})
                        self.option=None
            ui=UI();ui.feed(raw)
            # Extract only short structural statements relevant to browsing.
            # Do not echo arbitrary script contents, embedded credentials or
            # restore payloads; redact long opaque strings even on read lines.
            lines=[]
            for line in raw.splitlines():
                line=line.strip()
                if len(line)>500 or not re.search(r'fetch\s*\(|URLSearchParams|ajax\s*\(|function\s+\w*(?:browse|list|load|navigate)|action\s*[:=]\s*["\x27]\w*(?:browse|list)',line,re.I):continue
                if re.search(r'password|secret|token|cookie|authorization|restore|delete|download',line,re.I):continue
                line=re.sub(r'["\x27][A-Za-z0-9_+/=-]{32,}["\x27]','"[redacted]"',line)
                lines.append(line[:250])
                if len(lines)>=24:break
            def safe_id(x):
                return x if isinstance(x,str) and re.fullmatch(r'[A-Za-z0-9_.:/-]{0,180}',x) else ''
            return {'snapshot':ui.options[:3],
                    'forms':[{k:safe_id(v) for k,v in x.items()} for x in ui.forms[:15]],
                    'fields':[{k:safe_id(v) for k,v in x.items()} for x in ui.fields[:45]],
                    'scripts':[safe_id(x) for x in ui.scripts[:12]],
                    'browse_statements':lines}

        async def backup_contract():
            # Fixed first-party assets observed in the authenticated plugin page.
            # Static analysis only; never execute downloaded JavaScript.
            results={}
            for name in ('backup-api.js','backup-navigation.js','backup-modals-actions.js','backup-restore-validation.js','backup-queue.js'):
                try:
                    async with da.get(HOST+'/CMD_PLUGINS/backup_manager/images/js/'+name,
                                      allow_redirects=False) as r:
                        if r.status!=200:raise Blocked('script_http_'+str(r.status))
                        raw=(await bounded(r)).decode('utf-8','replace')
                    if '<html' in raw[:500].lower():raise Blocked('not_script')
                    lines=raw.splitlines()
                    selected=set()
                    pattern=r'fetch\s*\(|XMLHttpRequest|URLSearchParams|FormData|api(?:Request|Call|Post|Get)\s*\(|(?:action|method|backup_id|backupId|path|destination|target|overwrite)\s*[:=]|(?:async\s+)?function\s+\w*(?:list|browse|restore|queue|request|navigate)'
                    for i,line in enumerate(lines):
                        if re.search(pattern,line,re.I):
                            selected.update(range(max(0,i-2),min(len(lines),i+5)))
                    excerpts=[]
                    for i in sorted(selected):
                        line=lines[i].strip()
                        if not line or len(line)>400 or re.search(r'password|secret|cookie|authorization|csrf|token',line,re.I):continue
                        line=re.sub(r'["\x27][A-Za-z0-9_+/=-]{40,}["\x27]','"[redacted]"',line)
                        excerpts.append(str(i+1)+': '+line)
                        if len(excerpts)>=85:break
                    results[name]={'line_count':len(lines),'contract_lines':excerpts}
                except Blocked as e:results[name]={'state':str(e)}
                except Exception:results[name]={'state':'network_or_invalid_response'}
            return results

        async def backup_browse_stage(raw,interface):
            # Fixed recovery scope. Never restore an account, database or live
            # executable directly from an archive of unverified cleanliness.
            from aiohttp import FormData
            prefix='/CMD_PLUGINS/backup_manager/'
            report={'state':'preflight','domains':{}}
            try:
                opts=interface.get('snapshot',[])
                if len(opts)!=1 or opts[0].get('label')!='2026-12-06 00:50' or opts[0].get('value')!='4':
                    raise Blocked('snapshot_identity_changed')
                # Decode escaped URL strings without executing page scripts.
                from html import unescape
                from urllib.parse import urlsplit
                page=unescape(raw).replace(r'\/','/').replace(r'\u002f','/').replace(r'\u002F','/')
                sources=[page]
                for asset in ('backup-api.js','backup-navigation.js','backup-ui.js'):
                    async with da.get(HOST+prefix+'images/js/'+asset,allow_redirects=False) as r:
                        if r.status==200:sources.append((await bounded(r)).decode('utf-8','replace'))
                urls=set()
                for code in sources:
                    candidates=set(re.findall(r'\bapiUrl["\x27]?\s*[:=]\s*["\x27]([^"\x27]+)["\x27]',code))
                    candidates.update(re.findall(r'["\x27]((?:/CMD_PLUGINS/backup_manager/)?[A-Za-z0-9_/-]*api[A-Za-z0-9_.-]*\.(?:html|php|json))["\x27]',code,re.I))
                    for value in candidates:
                        try:
                            parsed=urlsplit(value)
                            if parsed.netloc and (parsed.scheme!='https' or parsed.netloc!=urlsplit(HOST).netloc):continue
                            if parsed.query or parsed.fragment:continue
                            path=parsed.path
                            if not path.startswith('/'):path=prefix+path
                            if path==prefix.rstrip('/') or (path.startswith(prefix) and re.fullmatch(r'[A-Za-z0-9_./-]+',path) and '..' not in path and '/images/' not in path):
                                urls.add(path)
                        except ValueError:continue
                report['configured_api_candidates']=sorted(urls)
                # Read-only discovery on the already observed plugin route; a
                # candidate is accepted only if it returns structured snapshot
                # files with the expected domain root. No guessed POST route.
                candidates=sorted(urls|{prefix,prefix.rstrip('/')})
                verified=[]
                for path in candidates[:12]:
                    try:
                        async with da.get(HOST+path,params={'action':'get_files','backup':'4','path':''},allow_redirects=False) as r:
                            if r.status!=200:continue
                            data=json.loads(await bounded(r))
                        if isinstance(data,dict) and data.get('status')=='success' and str(data.get('current_path','')).strip('/')=='' and isinstance(data.get('files'),list) and any(isinstance(x,dict) and x.get('name')=='domains' for x in data['files']):
                            verified.append(path)
                    except Exception:continue
                report['verified_read_routes']=verified
                if len(verified)!=1:raise Blocked('backup_read_route_not_unambiguous')
                url=HOST+verified[0]
                urls={verified[0]}
                async def api(action,**params):
                    async with da.get(url,params={'action':action,**params},allow_redirects=False) as r:
                        if r.status!=200:raise Blocked('backup_api_http_'+str(r.status))
                        obj=json.loads(await bounded(r))
                        if not isinstance(obj,dict) or obj.get('status')!='success':raise Blocked('backup_api_not_success')
                        return obj
                async def listing(path):
                    obj=await api('get_files',backup='4',path=path)
                    if str(obj.get('current_path','')).strip('/')!=path.strip('/'):raise Blocked('backup_path_mismatch')
                    rows=obj.get('files')
                    if not isinstance(rows,list) or len(rows)>5000:raise Blocked('backup_listing_unverified')
                    entries={}
                    for row in rows:
                        if not isinstance(row,dict):raise Blocked('backup_entry_unverified')
                        n=row.get('name')
                        if not isinstance(n,str) or not n or '/' in n or n in entries:raise Blocked('backup_entry_unverified')
                        entries[n]=row
                    return entries
                report['api_path']=next(iter(urls))
                roots=await listing('')
                report['root_has_domains']='domains' in roots
                if 'domains' not in roots:raise Blocked('backup_domains_missing')
                domains=await listing('domains')
                for domain in DOMAINS:
                    out={'present':domain in domains}
                    report['domains'][domain]=out
                    if domain not in domains:continue
                    try:
                        base='domains/'+domain
                        if 'public_html' not in await listing(base):raise Blocked('backup_webroot_missing')
                        rows=await listing(base+'/public_html')
                        core=('wp-admin','wp-includes','wp-content','wp-config.php','wp-load.php','wp-blog-header.php','index.php')
                        out['core_entries']={n:n in rows for n in core}
                        out['entry_count']=len(rows)
                        if domain!=DOMAINS[1] or not repair:continue
                        # First prove the restore route on one non-public file.
                        # The UI's own validation requires a full target file path.
                        if not all(n in rows for n in core):raise Blocked('backup_core_incomplete')
                        name='wp-blog-header.php'
                        source=base+'/public_html/'+name
                        marker=PRIVATE+'/cooling-snapshot4-stage-20261216'
                        target=marker+'/'+name
                        if name in await list_names(base+'/public_html'):raise Blocked('live_file_no_longer_missing')
                        # Verify the exact restore job type from the observed UI assets.
                        jobtypes=set()
                        for asset in ('backup-modals-core.js','backup-modals-dialogs.js','backup-modals-actions.js'):
                            async with da.get(HOST+prefix+'images/js/'+asset,allow_redirects=False) as r:
                                if r.status!=200:continue
                                code=(await bounded(r)).decode('utf-8','replace')
                            jobtypes.update(re.findall(r'\.addJob\(\s*["\x27](restore(?:_file|_files)?)["\x27]\s*,',code))
                        out['restore_job_types']=sorted(jobtypes)
                        if len(jobtypes)!=1:raise Blocked('restore_job_type_unverified')
                        await check_dir(PRIVATE)
                        if marker.rsplit('/',1)[1] in await list_names(PRIVATE):
                            out['stage_state']='existing_marker_no_retry'
                            try:out['staged_file_verified']=await stat(target)=='file'
                            except Blocked:out['staged_file_verified']=False
                            continue
                        await post('mkdir',{'path':marker})
                        await check_dir(marker)
                        if await list_names(marker):raise Blocked('staging_not_empty')
                        # No retry after an uncertain POST. The persistent marker
                        # intentionally prevents duplicate jobs across restarts.
                        form=FormData(default_to_multipart=True)
                        for k,v in {'action':'add_job','job_type':next(iter(jobtypes)),
                                    'backup_number':'4','source_path':source,'target_path':target}.items():
                            form.add_field(k,v)
                        out['stage_state']='submission_uncertain_no_retry'
                        async with da.post(url,data=form,allow_redirects=False) as r:
                            out['stage_http']=r.status
                            if r.status!=200:raise Blocked('stage_http_'+str(r.status))
                            obj=json.loads(await bounded(r))
                        if obj.get('status')!='success':raise Blocked('stage_not_accepted')
                        out['stage_state']='accepted_private_file_restore'
                        jobid=obj.get('job_id',obj.get('id'))
                        if isinstance(jobid,(str,int)) and re.fullmatch(r'[A-Za-z0-9_-]{1,100}',str(jobid)):
                            out['job_id']=str(jobid)
                    except Blocked as e:out['reason']=str(e)
                    except Exception:out['reason']='network_or_invalid_response'
                report['state']='backup_paths_checked'
            except Blocked as e:report['state']=str(e)
            except Exception:report['state']='network_or_invalid_response'
            return report

        async def backup_manager_probe():
            # Owner-supplied H105 Backup Manager URL. GET only, no session export,
            # no execution of plugin-supplied code and no guessed restore calls.
            report={}
            for label,path in (('plugin','/CMD_PLUGINS/backup_manager/'),
                               ('evolution','/evo/plugin?src=%2FCMD_PLUGINS%2Fbackup_manager%2F')):
                try:
                    async with da.get(HOST+path,allow_redirects=False) as r:
                        raw=(await bounded(r)).decode('utf-8','replace')
                        low=raw.lower()
                        report[label]={'http':r.status,'login_page':bool(re.search(r'name=["\x27](?:password|username)["\x27]',low)),
                            'backup_manager_marker':any(x in low for x in ('backup_manager','backup manager','menedżer kopii zapasowych')),
                            'date_candidates':sorted(set(re.findall(r'2026-(?:10|11|12)-[0-3][0-9](?:[ T][0-2][0-9]:[0-5][0-9])?',raw)))[:30],
                            'auth_denied':any(x in low for x in ('access denied','not authorized','not permitted','invalid login key','permission denied'))}
                        if label=='plugin' and r.status==200 and report[label]['backup_manager_marker'] and not report[label]['auth_denied']:
                            report[label]['interface']=backup_interface(raw)
                            report[label]['contract']=await backup_contract()
                            report[label]['recovery']=await backup_browse_stage(raw,report[label]['interface'])
                except Blocked as e:report[label]={'state':str(e)}
                except Exception:report[label]={'state':'network_or_invalid_response'}
            return report

        async def detailed(domain):
            root='domains/'+domain+'/public_html'
            report={'paths':{},'http':{},'local_logs':{},'config_flags':{}}
            report['h105_recovery_layout']=await h105_recovery_layout(domain)
            report['backup_inventory']=await backup_inventory(domain)
            report['index_diagnosis']=await index_diagnosis(domain)
            report['server_log_categories']=await log_categories(domain)
            for label,path in (('root',root),('domain','domains/'+domain),('home_backups','backups')):
                try:
                    names=await list_names(path)
                    report.setdefault('inventory',{})[label]={'count':len(names),
                        'wp_core_entries':sorted(names.intersection({'wp-admin','wp-includes','wp-content','wp-config.php','wp-load.php','index.php'})),
                        'backup_candidates':sum(bool(re.search(r'backup|archive|snapshot|\.tar(?:\.gz)?$|\.zip$',n,re.I)) for n in names)}
                except Blocked as e:report.setdefault('inventory',{})[label]={'state':str(e)}
                except Exception:report.setdefault('inventory',{})[label]={'state':'network_or_invalid_response'}
            # Metadata only: never download wp-config.php or return file contents.
            for label,path in (
                ('domain','domains/'+domain),('public_html',root),
                ('private_html','domains/'+domain+'/private_html'),
                ('index.php',root+'/index.php'),('wp-config.php',root+'/wp-config.php'),
                ('wp-load.php',root+'/wp-load.php'),('wp-includes',root+'/wp-includes'),
                ('wp-admin',root+'/wp-admin'),('wp-content',root+'/wp-content'),
                ('plugins',root+'/wp-content/plugins'),('.htaccess',root+'/.htaccess'),
                ('.user.ini',root+'/.user.ini'),('php.ini',root+'/php.ini')):
                try:report['paths'][label]=await stat(path) or 'not_confirmed'
                except Blocked as e:report['paths'][label]=str(e)
                except Exception:report['paths'][label]='network_or_invalid_response'
            for label,path in (
                ('home','/'),('index','/index.php'),('login','/wp-login.php'),
                ('rest','/wp-json/'),('static','/wp-includes/js/jquery/jquery.min.js'),
                ('robots','/robots.txt')):
                try:
                    async with public.get('https://'+domain+path,allow_redirects=False,
                                          headers={'Cache-Control':'no-cache'}) as r:
                        raw=await r.content.read(16384)
                        lower=raw.lower()
                        report['http'][label]={'status':r.status,'bytes_sampled':len(raw),
                            'database_error':b'error establishing a database connection' in lower,
                            'critical_error':b'critical error' in lower,
                            'resource_error':any(x in lower for x in (b'resource limit',b'no space left',b'disk quota',b'allowed memory size'))}
                except Exception:report['http'][label]={'status':None}
            # Read only fixed diagnostic files, after verifying the exact parent;
            # keep all raw text in process memory, never print or return it.
            for label,path in (
                ('root_error',root+'/error_log'),
                ('wp_debug',root+'/wp-content/debug.log')):
                try:
                    await check_dir(path.rsplit('/',1)[0])
                    if await stat(path)!='file':
                        report['local_logs'][label]={'state':'not_confirmed'};continue
                    async with da.get(HOST+'/api/filemanager/download',params={'path':path},
                                      allow_redirects=False) as r:
                        if r.status!=200:raise Blocked('download_http_'+str(r.status))
                        raw=(await bounded(r)).decode('utf-8','replace')
                    low=raw.lower()
                    report['local_logs'][label]={'state':'read','fatal_count':len(re.findall(r'php fatal error|php parse error',low)),
                        'resource_error':any(x in low for x in ('allowed memory size','no space left','disk quota','maximum execution time')),
                        'database_error':any(x in low for x in ('error establishing a database connection','mysqli_sql_exception','access denied for user')),
                        'permission_error':'permission denied' in low}
                except Blocked as e:report['local_logs'][label]={'state':str(e)}
                except Exception:report['local_logs'][label]={'state':'network_or_invalid_response'}
            for label,path in (('htaccess',root+'/.htaccess'),('user_ini',root+'/.user.ini'),('php_ini',root+'/php.ini')):
                try:
                    await check_dir(root)
                    if await stat(path)!='file':continue
                    async with da.get(HOST+'/api/filemanager/download',params={'path':path},allow_redirects=False) as r:
                        if r.status!=200:raise Blocked('download_http_'+str(r.status))
                        raw=(await bounded(r)).decode('utf-8','replace').lower()
                    report['config_flags'][label]={'read':True,'php_value':bool(re.search(r'(?m)^\s*php_(?:value|flag)\s',raw)),
                        'handler_directive':bool(re.search(r'(?m)^\s*(?:addhandler|sethandler)\s',raw)),
                        'auto_prepend':bool(re.search(r'(?m)^\s*auto_prepend_file\s*=',raw))}
                except Exception:report['config_flags'][label]={'read':False}
            return report
        result['h105_backup_manager']=await backup_manager_probe()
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
                    out['state']='log_unavailable';out['reason']=str(e);out['details']=await detailed(domain);continue
                out['http_before']=(await http(domain))[0]
                if out['http_before']!=500:out['state']='no_http_500';continue
                await asyncio.sleep(1)
                after=await log(domain)
                evidence=classify(domain,before,after);out.update(evidence)
                if evidence.get('reason')!='fresh_plugin_fatal' or not out['wordpress_directory']:
                    out['details']=await detailed(domain)
                if not repair or evidence.get('reason')!='fresh_plugin_fatal' or not out['wordpress_directory']:
                    out['state']='diagnosed_no_plugin_mutation'
                    # Previous trial found custom rules. Do not retry or remove them.
                    out['next_action']='select_verified_domain_backup_or_host_php_repair'
                    continue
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
