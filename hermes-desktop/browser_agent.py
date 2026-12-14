"""Session-scoped calls to the pinned companion. The model never sees a credential or the page."""
import asyncio
import hashlib
import json
import re
import secrets
import time
import unicodedata
import central
import intents

# Only these actions can be chosen without a second human turn. The extension
# independently enforces its ownership, tab, field and approval rules throughout.
AUTO={'tab_list','tab_snapshot','tab_scroll','tab_scroll_to','browser_context_status',
      'browser_control_status','browser_event_log','browser_context_journal',
      'browser_text_utility','browser_get_context'}
HELP=('Wybierz stronę na górze i kliknij „Odczytaj kartę”. W czacie wpisz np. '
      '„Pokaż listę kart”, „Odczytaj kartę”, „Pobierz kontekst”, „Przewiń w dół”, „Kliknij @e1” lub „Wpisz @e2 Przykład”. '
      'Polecenie „AI: …” zleca wybór narzędzia Qwenowi. „Sterowanie” udostępnia pełną listę '
      'i pozwala wstawić gotowe polecenie. Zmiany wymagają potwierdzenia w tej rozmowie.')
ATTACH='Wybierz stronę na górze panelu i naciśnij „Odczytaj kartę”. Potem ponów polecenie w tej samej rozmowie.'
GUIDE={
 'tab_list':'lista kart', 'tab_snapshot':'odczyt strony', 'tab_scroll':'przewijanie',
 'tab_screenshot':'zrzut ekranu','tab_navigate':'przejście do adresu',
 'tab_create':'nowa karta','tab_group':'grupowanie','tab_ungroup':'rozgrupowanie',
 'browser_text_utility':'obróbka tekstu','browser_control_status':'stan sterowania',
 'browser_context_status':'stan kontekstu','browser_context_journal':'historia kontekstu',
 'browser_event_log':'dziennik zdarzeń','browser_clear_context':'usuń kontekst',
 'browser_get_context':'pobierz kontekst','tab_back':'wstecz','tab_close':'zamknij kartę',
 'tab_scroll_to':'przewiń do elementu','tab_drag':'przeciągnij','tab_select':'wybór opcji',
 'tab_hover':'wskaż','tab_activate':'uaktywnij','tab_batch':'seria działań',
 'tab_click':'kliknij','tab_fill':'wypełnij pole','tab_type':'wpisz tekst','tab_press':'klawisz'
}
CONFIRM=re.compile(r'(?i)(potwierdzam|zatwierdzam|anuluj)\s+([0-9a-f]{6})[.!]?')
MODEL=re.compile(r'(?i)^(?:AI|Qwen|Agent)\s*:\s*(.+)$',re.S)
BASE_ID=re.compile(r'(?<![a-zA-Z0-9_])(?:tab|browser)_[a-z_]+(?![a-zA-Z0-9_])')
LINKED=re.compile(r'(?i)\b(?:kart(?:a|y|ę|e|ach|ami|ą)?|stron(?:a|y|ę|ie|ą)|przeglądar\w+|przegladar\w+|sterowani\w+|kontekst\w*|ekran\w*|zakład\w+)\b')
META=re.compile(r'(?i)\b(?:instal\w*|wdro[żz]\w*|renderze|zainstal\w*|uprawnie\w*|serwer\w*|wys[ły]\w*|op[łl]a[cć]\w*|kup\w*|p[łl]atno\w*)\b')
SAFE_DEFAULT={'tab_list','tab_snapshot','browser_control_status','browser_context_status'}
class Refusal(Exception):
    pass

def fold(s):
    return ''.join(c for c in unicodedata.normalize('NFKD',s.lower().replace('ł','l')) if not unicodedata.combining(c))

def fenced(text,limit=2400):
    text=str(text).replace(chr(96),'ˋ')
    text=''.join(c for c in text if c in '\n\t' or not unicodedata.category(c).startswith('C'))
    text=text[:limit]+(' …' if len(text)>limit else '')
    return '\n\n' + chr(96)*3 + 'text\n' + text + '\n' + chr(96)*3

def compact(value):
    return json.dumps(value,ensure_ascii=False,separators=(',',':'))

def target(turn):
    c=turn.get('browser_control')
    if (not isinstance(c,dict) or c.get('route')!='extension-controller'
        or c.get('availability')!='available' or c.get('state')!='ready'
        or c.get('lease_owned') is not True or type(c.get('tab_id')) is not int or c['tab_id']<=0):
        return None
    return c

def binding(c):
    if not c:return ''
    value=[c.get(k) for k in ('controller_id','tab_id','document_generation','url','frame_id')]
    return hashlib.sha256(compact(value).encode()).hexdigest()

def safe_result(v,secret):
    if isinstance(v,dict):
        return {k:safe_result(x,secret) for k,x in v.items() if not re.search(
            r'(?i)(?:key|token|secret|cookie|authorization|^dataurl$|password|^headers|_path|credential|^media$|^html$)',k)}
    if isinstance(v,list):return [safe_result(x,secret) for x in v[:60]]
    if isinstance(v,str):
        s=re.sub(r'(https?://[^\s?#]+)[?#][^\s]*',r'\1',v.replace(secret,'[ukryto]'))
        s=re.sub(r'(?i)(?:bearer\s+|sk-|gh[pousr]_|github_pat_)[a-z0-9._-]{8,}','[ukryto]',s)
        return s[:5000]
    return v

def outcome(tool,result,secret):
    if isinstance(result,dict):
        if (result.get('success') is False or result.get('ok') is False or result.get('error')
                or result.get('status') in ('error','rejected','denied','failed')):
            code=str(result.get('code') or result.get('error') or 'odmowa')
            if code in ('no_browser','target_not_attached','lease_not_owned','target_unavailable'):raise Refusal(ATTACH)
            if code in ('timeout','cancelled','browser_unavailable'):
                raise Refusal('Nie mam potwierdzenia. Sprawdź stan karty przed ponownym wysłaniem.')
            if not re.fullmatch('[a-z0-9_]{1,54}',code):code='odmowa'
            raise Refusal('Narzędzie odmówiło wykonania ('+code+').')
        if tool in ('browser_context_status','browser_control_status') and result.get('available') is False:
            raise Refusal('Brakuje aktualnego kontekstu. '+ATTACH)
        if tool=='browser_clear_context' and result.get('available') is False:
            return 'Wtyczka nie udostępnia już kontekstu dla tego kroku.'
        if tool=='tab_screenshot':
            if not str(result.get('dataUrl','')).startswith('data:image/png;base64,'):raise Refusal('Brak obrazu.')
            return 'Zrzut jest dostępny przez dwie minuty w panelu „Sterowanie” pod przyciskiem „Pokaż zrzut”.'
        if tool=='tab_scroll':
            return 'Przeglądarka potwierdziła polecenie przewinięcia.'
        if tool=='tab_snapshot':
            for key in ['snapshot','text','content']:
                if isinstance(result.get(key),str) and result[key]:
                    result=result[key];break
    if result is None or result is False:raise Refusal('Brak potwierdzenia z przeglądarki.')
    visible=safe_result(result,secret)
    return fenced(visible if isinstance(visible,str) else json.dumps(visible,ensure_ascii=False,indent=2))

class BrowserAgent:
    def __init__(self,ctx,slots,invoke,validate):
        self.ctx=ctx
        self.slots=slots
        self.invoke=invoke
        self.validate=validate
        self.pending={}
        self.last_context={}
        self.images={}
        if set(ctx.schemas)!=set(GUIDE):raise RuntimeError('Unexpected companion tool inventory')

    async def choose(self,prompt,precise):
        # The planner only receives this user instruction, never browser output,
        # previous model responses, browser context, tokens, or tool results.
        if len(prompt)>1200:raise Refusal('Skróć polecenie AI do 1200 znaków.')
        if precise and len(precise)>1:
            return precise,'Polecenie wieloetapowe'
        choices=sorted(self.ctx.schemas)
        list_query=re.search(r'\b(?:karty|kart|kartach|zakladki|zakladek|tabs)\b',fold(prompt))
        page_query=re.search(r'\b(?:stron\w*|karcie|karte|page)\b',fold(prompt))
        control_query=re.search(r'\b(?:sterowan\w*|polaczen\w*|kontekstu)\b',fold(prompt))
        if precise:
            choices=sorted({precise[0][0],'tab_snapshot','tab_list','browser_control_status'})
            if precise[0][0]=='tab_list':
                choices=sorted(SAFE_DEFAULT|{'tab_screenshot','browser_context_journal','browser_event_log'})
            if prompt.startswith('/tool ') or precise[0][0] in ('tab_type','tab_fill','tab_select'):
                prompt=GUIDE[precise[0][0]]
            else:
                prompt=re.sub(r'https?://\S+','[adres]',prompt)
        elif (list_query or page_query or control_query or re.search(r'(?i)(?:pokaż|pokaz|sprawdź|sprawdz|które|ktore|jakie|odczytaj|wypisz|widzi|wyświetl)',prompt)) and not re.search(r'(?i)(?:zrzut|screenshot|zamknij|przewi[nń]|kliknij|wr[oó][cć]|otw[oó]rz|wstecz)',prompt):
            choices=sorted(SAFE_DEFAULT)
        # Give the small central model worked examples in the same chat format.
        # Only public, fixed examples are used. They are not earlier user turns.
        examples={'tab_snapshot':'Co jest napisane na tej stronie?',
                  'browser_control_status':'Sprawdź stan sterowania',
                  'tab_list':'Jakie karty są otwarte w przeglądarce?',
                  'browser_context_status':'Sprawdź stan kontekstu'}
        if precise:
            name=precise[0][0]
            examples[name]=examples.pop(name,GUIDE[name])
        elif page_query and not list_query:
            examples['tab_snapshot']=examples.pop('tab_snapshot')
        elif list_query:
            examples['tab_list']=examples.pop('tab_list')
        elif control_query:
            examples['browser_control_status']=examples.pop('browser_control_status')
        examples=[(k,v) for k,v in examples.items() if k in choices][-4:]
        messages=[]
        for label,ex in examples:
            messages.extend([{'role':'user','content':'Podaj nazwę funkcji dla zdania: '+ex},
                             {'role':'assistant','content':label}])
        menu=', '.join(n for n in choices if n not in dict(examples))
        request='Podaj nazwę funkcji dla zdania: '+prompt
        if menu:messages[0]['content']='Dodatkowe etykiety: '+menu+'. '+messages[0]['content']
        messages.append({'role':'user','content':request})
        try:
            result=await central.infer(messages)
        except Exception:
            if precise and precise[0][0] in AUTO:return precise,'Polecenie bezpośrednie po braku odpowiedzi AI'
            raise Refusal('Nie uzyskałem decyzji Qwena. Możesz użyć polecenia bez prefiksu AI.')
        selected=set(BASE_ID.findall(result.lower()))
        if len(selected)!=1 or not selected.issubset(choices):
            if precise:return precise,'Polecenie bezpośrednie po niejednoznacznym wyborze AI'
            raise Refusal('Qwen nie wskazał jednego narzędzia. Podaj czynność i cel, np. „Pokaż listę kart”.')
        name=selected.pop()
        if precise:
            if name==precise[0][0]:return precise,'Wybór Qwena'
            return precise,'Polecenie bezpośrednie po rozbieżnym wyborze AI'
        if name in SAFE_DEFAULT:
            if (list_query and not page_query and name!='tab_list') or (page_query and not list_query and not control_query and name=='tab_list'):
                raise Refusal('Wybór AI nie pasuje do celu. Użyj „Pokaż listę kart” lub „Odczytaj kartę”.')
            return [(name,{})],'Wybór Qwena'
        # Reject invented URLs, fields, typed text, refs, tab IDs and other arguments.
        if name in ('tab_back','tab_screenshot','tab_close','tab_activate','browser_clear_context'):
            return [(name,{})],'Propozycja Qwena'
        if name=='tab_scroll':
            s=fold(prompt)
            for word,direction in [('dol','down'),('gor','up'),('lewo','left'),('prawo','right')]:
                if word in s:return [(name,{'direction':direction})],'Wybór Qwena'
        raise Refusal('Qwen wskazał '+name+'. Uzupełnij dokładne argumenty w „Sterowanie” i wybierz „Wstaw do czatu”.')

    def prepare(self,plan,c):
        if not isinstance(plan,list) or not 1<=len(plan)<=5:raise Refusal('Wybierz od jednej do pięciu czynności.')
        out=[]
        for tool,args in plan:
            if tool not in self.ctx.schemas or not isinstance(args,dict):raise Refusal('Nieznane narzędzie lub parametry.')
            args=dict(args)
            schema=self.ctx.schemas[tool]['parameters']
            if tool.startswith('tab_'):
                if not c:raise Refusal(ATTACH)
                if 'tab_id' in schema.get('properties',{}):
                    if args.get('tab_id',c['tab_id'])!=c['tab_id'] and tool not in ('tab_activate','tab_close'):
                        raise Refusal('Ta karta nie jest celem bieżącej rozmowy.')
                    args.setdefault('tab_id',c['tab_id'])
            if tool=='tab_batch' and len(args.get('actions') or [])>8:
                raise Refusal('Podziel serię na najwyżej osiem działań.')
            if len(plan)>1 and tool not in AUTO:raise Refusal('Polecenia zmieniające stronę wysyłaj pojedynczo.')
            self.validate(schema,args)
            out.append((tool,args))
        return out

    async def route(self,sid,prompt,turn,request):
        try:
            return await self._route(sid,prompt,turn,request)
        except Refusal as e:return str(e)
        except Exception as e:
            print('MSW-ACTION rejected',type(e).__name__)
            return 'Brak potwierdzenia wykonania. Sprawdź kartę i argumenty narzędzia, zanim ponowisz operację.'

    async def _route(self,sid,prompt,turn,request):
        c=target(turn)
        source='Polecenie bezpośrednie'
        confirm=CONFIRM.fullmatch(prompt)
        old=self.pending.pop(sid,None)
        if confirm:
            if not old or old[0]!=confirm[2].lower() or old[1]<time.monotonic():
                raise Refusal('Potwierdzenie wygasło lub nie dotyczy tej rozmowy. Niczego nie uruchomiłem.')
            if confirm[1].lower()=='anuluj':return 'Anulowano. Niczego nie uruchomiłem.'
            if old[2]!=binding(c):raise Refusal('Karta lub dokument zmieniły się. Zleć czynność ponownie.')
            plan=old[3]
            source='Zatwierdzone polecenie'
        else:
            if fold(prompt).strip(' .!?') in ('narzedzia','pomoc przegladarki','pomoc narzedzi','jak sterowac przegladarka'):
                return HELP
            forced=MODEL.match(prompt)
            text=forced[1].strip() if forced else prompt
            if re.match(r'(?i)^(?:narz[eę]dzie|!tool)\s+',text):
                text='/tool '+text.split(None,1)[1]
            if fold(text).strip(' .!?') in ('pobierz kontekst','odczytaj kontekst','pobierz kontekst karty'):
                if not c:raise Refusal(ATTACH)
                plan=[('browser_get_context',{})]
                forced=None
            else:plan=None
            try:
                if not plan:plan=intents.parse(text)
            except ValueError as exc:
                if not forced or text.startswith('/tool '):return 'Nie uruchomiłem narzędzia. '+str(exc)[:230]
                plan=None
            unknown=not plan and LINKED.search(text) and re.search(r'(?i)^(?:hermes(?:ie)?[, ]+)?(?:sprawdź|sprawdz|ustal|pokaż|pokaz|odczytaj|wyświetl|wypisz|zobacz|jakie|kt[oó]re|co widzisz)\b',text)
            # Natural questions also use the classifier, with a checked fallback for the common reads.
            read_question=plan and plan[0][0] in ('tab_snapshot','tab_list') and fold(text).startswith(('co ','jakie ','ktore '))
            if forced or unknown or read_question:
                if not plan and META.search(text):return 'Model nie ma dostępu wykonawczego do serwera, instalatora ani wysyłki. Nie uruchomiłem żadnego narzędzia.'
                if not plan and not LINKED.search(text) and not BASE_ID.search(text):
                    return 'Podaj, co mam zrobić w przeglądarce. '+HELP
                plan,source=await self.choose(text,plan)
            if not plan:
                if text.startswith('/tool '):return HELP
                if META.search(text) and re.search(r'(?i)^(?:proszę |prosze )?(?:zainstal|instaluj|wdro[żz]|uruchom|opublikuj|wyślij|wyslij)',text):
                    return 'Ten czat obsługuje narzędzia przeglądarki. Nie ma dostępu do wdrożeń na serwerze i nie potwierdza instalacji. Niczego nie wykonałem.'
                return None
            latest=plan==[('browser_get_context',{})]
            if not latest:plan=self.prepare(plan,c)
            if any(t not in AUTO for t,a in plan):
                if len(compact(plan))>2700:raise Refusal('Podziel działanie na krótsze kroki, żeby sprawdzić pełną treść przed potwierdzeniem.')
                code=secrets.token_hex(3)
                self.pending[sid]=(code,time.monotonic()+120,binding(c),plan)
                desc='\n'.join(t+' '+compact(a) for t,a in plan)
                return ('Czekam na zgodę. Sprawdź operację i kartę.'+fenced(desc,2800)+
                    '\n\nW ciągu dwóch minut wpisz **Potwierdzam '+code+'** albo **Anuluj '+code+'**. '
                    'Rozszerzenie może też poprosić o zgodę na stronie.')
        if self.slots.locked():raise Refusal('Sterowanie jest zajęte. Poczekaj na zakończenie operacji.')
        results=[]
        async with self.slots:
            # Use the original companion's BCP parser, ownership hooks and one-use leases.
            # Refresh only when the user actually asks for the page context or its status.
            need_context=any(t in ('browser_control_status','browser_context_status') or
                             (t=='browser_get_context' and not a) for t,a in plan)
            if need_context and c:
                self.ctx.owners[sid]['turn_id']=secrets.token_hex(16)
                self.last_context[sid]=binding(c)
                await asyncio.to_thread(self.ctx.hooks['pre_llm_call'],**self.ctx.owners[sid],user_message=compact(turn))
            for tool,args in plan:
                if tool=='browser_get_context':
                    if not c or self.last_context.get(sid,binding(c))!=binding(c):raise Refusal(ATTACH)
                    if not args:
                        meta=await asyncio.to_thread(self.invoke,sid,'browser_context_status',{})
                        if not isinstance(meta,dict) or not meta.get('available') or not meta.get('context_id'):
                            raise Refusal('Kontekst nie jest dostępny. Odśwież odczyt karty.')
                        args={'context_id':meta['context_id']}
                if request.transport is None or request.transport.is_closing():
                    raise Refusal('Rozmowa przerwana. Sprawdź kartę przed ponowieniem.')
                start=time.monotonic()
                try:
                    value=await asyncio.to_thread(self.invoke,sid,tool,args)
                    text=outcome(tool,value,self.ctx._bearer[7:].decode())
                    if tool=='tab_screenshot':
                        self.images.clear()
                        self.images[sid]=(time.monotonic()+120,value['dataUrl'])
                        asyncio.get_running_loop().call_later(121,self.expire)
                except Refusal as exc:
                    print('MSW-ACTION refused',tool)
                    results.append('**'+tool+'** · '+str(exc))
                    break
                except Exception as exc:
                    print('MSW-ACTION stopped',tool,type(exc).__name__)
                    results.append('**'+tool+'** · Nie uzyskałem potwierdzenia. Sprawdź stan przed ponowieniem.')
                    break
                took=round((time.monotonic()-start)*1000)
                print('MSW-ACTION ok',tool,took,'ms', 'model' if source=='Wybór Qwena' else 'direct')
                results.append('**'+tool+'** · potwierdzone przez wtyczkę · '+str(took)+' ms\n'+text)
        return source+'\n\n'+'\n\n'.join(results)

    def expire(self):
        self.images={sid:x for sid,x in self.images.items() if x[0]>time.monotonic()}
