"""Parse only explicit commands written by the person in the panel.

No I/O or execution. The caller still validates against the live plugin schemas,
session, target and permissions. Never feed model output or page text here.
"""
import json
import re
from urllib.parse import urlsplit

# Required keys are checked early for a useful message. Full schema validation
# belongs to the same companion path used by the manual control panel.
_REQUIRED = {
    'browser_context_status': (), 'browser_get_context': ('context_id',),
    'browser_clear_context': (), 'browser_control_status': (),
    'browser_context_journal': (), 'browser_event_log': (),
    'browser_text_utility': ('action', 'text'),
    'tab_back': (), 'tab_batch': ('actions',), 'tab_click': (),
    'tab_drag': ('ref', 'to_ref'), 'tab_fill': ('ref', 'value'),
    'tab_hover': ('ref',), 'tab_navigate': ('url',), 'tab_press': ('key',),
    'tab_screenshot': (), 'tab_scroll': ('direction',), 'tab_scroll_to': ('ref',),
    'tab_select': ('ref', 'value'), 'tab_snapshot': (), 'tab_activate': ('tab_id',),
    'tab_close': ('tab_id',), 'tab_create': ('url',), 'tab_group': ('tab_ids',),
    'tab_ungroup': ('tab_ids',), 'tab_list': (), 'tab_type': ('ref', 'text'),
}
TOOLS = frozenset(_REQUIRED)
_CHAIN = frozenset(('tab_list', 'tab_snapshot', 'tab_scroll', 'tab_scroll_to',
                    'browser_context_status', 'browser_control_status',
                    'browser_context_journal', 'browser_event_log'))
_JOIN = re.compile(r'\s*,?\s+(?:(?:a|i|and)\s+)?(?:nast[eę]pnie|potem|then)\b[,:]?\s*', re.I)
_PL = str.maketrans('ąćęłńóśźż', 'acelnoszz')
_ALIAS = {
    'tab_list': r'(?:(?:pokaz|wyswietl|wypisz|podaj) (?:liste )?(?:wszystkie )?(?:otwartych |otwarte )?kart[y]?|lista kart|(?:show |list )(?:all )?(?:open )?tabs)',
    'tab_snapshot': r'(?:(?:odczytaj|przeczytaj|pokaz zawartosc) (?:(?:aktualna|aktywna|biezaca|te|podlaczona|tej|aktywnej) )?(?:karte|strone|karty|strony)|(?:read|inspect) (?:the )?(?:current |active )?(?:tab|page))',
    'tab_screenshot': r'(?:(?:zrob|wykonaj) (?:zrzut ekranu|screenshot)|take (?:a )?screenshot)',
    'tab_back': r'(?:wroc do poprzedniej strony|cofnij strone|go back)',
    'browser_context_status': r'(?:(?:pokaz|sprawdz) (?:status|stan) kontekstu|show context status)',
    'browser_control_status': r'(?:(?:pokaz|sprawdz) (?:status|stan) sterowania|show control status)',
    'browser_event_log': r'(?:pokaz dziennik zdarzen|show event log)',
    'browser_context_journal': r'(?:pokaz (?:historie|dziennik) kontekstu|show context journal)',
    'browser_clear_context': r'(?:wyczysc kontekst przegladarki|clear browser context)',
}
_DIRECTIONS = {'gore':'up', 'dol':'down', 'lewo':'left', 'prawo':'right',
               'up':'up', 'down':'down', 'left':'left', 'right':'right'}
_REFS = {'kliknij':'tab_click', 'click':'tab_click', 'wskaz':'tab_hover',
         'hover':'tab_hover', 'przewin do':'tab_scroll_to', 'scroll to':'tab_scroll_to'}
_ID = {'pokaz':'tab_activate', 'aktywuj':'tab_activate', 'activate':'tab_activate',
       'zamknij':'tab_close', 'close':'tab_close'}
_EXAMPLE = 'Użyj np. „pokaż listę kart”, „odczytaj kartę” lub „przewiń w dół”.'


def _pairs(rows):
    result = dict(rows)
    if len(result) != len(rows):
        raise ValueError
    return result


def _invalid(_):
    raise ValueError


def _explicit(s):
    parts = s.split(None, 2)
    if len(parts) != 3:
        raise ValueError('Podaj nazwę i argumenty, np. /tool tab_snapshot {"full":true}')
    _, name, payload = parts
    if name not in TOOLS:
        raise ValueError('Wybierz nazwę z menu „Wszystkie narzędzia”.')
    try:
        args = json.loads(payload, object_pairs_hook=_pairs, parse_constant=_invalid)
        if not isinstance(args, dict):
            raise ValueError
        json.dumps(args, ensure_ascii=False, allow_nan=False).encode('utf-8')
    except (ValueError, OverflowError, RecursionError):
        raise ValueError('Podaj pojedynczy obiekt JSON z niepowtarzającymi się polami.') from None
    if any(k not in args for k in _REQUIRED[name]):
        raise ValueError('Wymagane pola to ' + ', '.join(_REQUIRED[name]) + '.')
    if name == 'tab_click' and set(args)-{'tab_id'} not in ({'ref'}, {'x','y'}):
        raise ValueError('Podaj identyfikator elementu ref lub obie współrzędne x i y.')
    return (name, args)


def _command(raw):
    # Literal URLs are neither completed nor lowercased. Explicit text input
    # and batch commands use the JSON form to keep arguments unambiguous.
    url = re.fullmatch(r'(otw[oó]rz(?: w nowej karcie)?|open(?: in new tab)?|przejd[zź] do|go to)\s+(https://\S+)', raw, re.I)
    if url:
        address = url[2]
        try:
            host = urlsplit(address)
            if not host.hostname or host.username is not None or host.port not in (None, 443):
                raise ValueError
        except ValueError:
            raise ValueError('Podaj publiczny adres HTTPS bez danych logowania.') from None
        return ('tab_create' if url[1].lower().startswith('o') else 'tab_navigate', {'url':address})

    line = ' '.join(raw.lower().translate(_PL).split()).rstrip('!.')
    line = re.sub(r'^(?:prosze|please),? ', '', line)
    readable=line.rstrip('?').strip()
    if re.fullmatch(r'(?:(?:co (?:jest |zostalo |widac |widzisz )?(?:(?:napisane|napisano|wyswietlone|widoczne|sie znajduje) )?na (?:tej |aktualnej |biezacej |otwartej )?(?:stronie|karcie))|(?:(?:pokaz|podaj|przeczytaj|odczytaj|wyswietl)(?: mi)? (?:tresc|tekst|zawartosc)(?: z)? (?:tej |aktualnej |biezacej |podlaczonej )?(?:strony|karty)))',readable):
        return ('tab_snapshot',{})
    if re.fullmatch(r'(?:jakie|ktore) (?:mam |sa )?(?:otwarte )?karty(?: mam| sa)?(?: otwarte)?(?: w przegladarce)?',readable):
        return ('tab_list',{})
    for name, pattern in _ALIAS.items():
        if re.fullmatch(pattern, line):
            return (name, {})
    if line in ('odczytaj cala strone', 'przeczytaj cala strone', 'read full page'):
        return ('tab_snapshot', {'full':True})
    m = re.fullmatch(r'(?:przewin|przescrolluj|scroll) (?:strone )?(?:w )?(gore|dol|lewo|prawo|up|down|left|right)(?: (?:o |by )?([0-9]{1,5})(?: ?px| pikseli| pixels)?)?', line)
    if m:
        args = {'direction':_DIRECTIONS[m[1]]}
        if m[2]:
            if not 100 <= int(m[2]) <= 5000:
                raise ValueError('Podaj od 100 do 5000 pikseli.')
            args['amount'] = int(m[2])
        return ('tab_scroll', args)
    m = re.fullmatch(r'(kliknij|click|wskaz|hover|przewin do|scroll to) (?:element )?@?(e[0-9]{1,8})', line)
    if m:
        return (_REFS[m[1]], {'ref':'@'+m[2]})
    m = re.fullmatch(r'(?i)(wpisz|wype[lł]nij(?: pole)?|wybierz|type|fill|select)\s+@?(e[0-9]{1,8})\s+(.+)', raw)
    if m:
        verb=m[1].lower().translate(_PL).split()[0]
        tool='tab_type' if verb in ('wpisz','type') else ('tab_fill' if verb in ('wypelnij','fill') else 'tab_select')
        val=m[3].strip()
        if val.startswith('"') and val.endswith('"'):
            val=val[1:-1]
        if not val or len(val)>240:
            raise ValueError('Wpisz od 1 do 240 znaków.')
        return tool,{'ref':'@'+m[2].lower(),('text' if tool=='tab_type' else 'value'):val}
    m = re.fullmatch(r'(nacisnij|press) (enter|tab|escape|arrowup|arrowdown|arrowleft|arrowright|home|end|pageup|pagedown|space|backspace|delete)',line)
    if m:
        return 'tab_press',{'key':next(k for k in 'Enter Tab Escape ArrowUp ArrowDown ArrowLeft ArrowRight Home End PageUp PageDown Space Backspace Delete'.split() if k.lower()==m[2])}
    m = re.fullmatch(r'(przeciagnij|drag) @?(e[0-9]{1,8}) (?:do|to) @?(e[0-9]{1,8})', line)
    if m:
        return ('tab_drag', {'ref':'@'+m[2], 'to_ref':'@'+m[3]})
    m = re.fullmatch(r'(pokaz|aktywuj|activate|zamknij|close) (?:karte|tab) (?:nr |id )?([1-9][0-9]{0,9})', line)
    if m:
        return (_ID[m[1]], {'tab_id':int(m[2])})
    m = re.fullmatch(r'(zgrupuj|rozgrupuj|group|ungroup) (?:karty|tabs) ([1-9][0-9]{0,9}(?:, *[1-9][0-9]{0,9})+)', line)
    if m:
        ids = [int(i) for i in m[2].split(',')]
        if len(ids) != len(set(ids)):
            raise ValueError('Podaj różne numery kart rozdzielone przecinkami.')
        return ('tab_group' if m[1] in ('zgrupuj','group') else 'tab_ungroup', {'tab_ids':ids})
    if re.match(r'^(?:przewin|scroll|kliknij|click|przeciagnij|drag|wypelnij pole|wpisz @?e[0-9]+|type @?e[0-9]+|wybierz @?e[0-9]+)\b', line):
        raise ValueError('Podaj kierunek przewijania lub numer elementu z odczytu, np. „kliknij @e3”. Do wpisywania użyj /tool tab_type {"ref":"@e3","text":"Tekst"}.')
    if re.match(r'^(?:zamknij|aktywuj|zgrupuj|rozgrupuj|close|activate|group|ungroup) (?:kart\w*|tabs?)\b', line):
        raise ValueError('Podaj identyfikator z listy kart. Do grupowania oddziel numery przecinkami.')
    if re.match(r'^(?:otworz|przejdz do|open|go to)(?:$| (?:https?:|www\.|strone|karte|w nowej karcie|tab|page))', line):
        raise ValueError('Podaj pełny adres, np. „otwórz https://example.org/”.')
    if re.fullmatch(r'(?:odczytaj|przeczytaj|read|pokaz karty|zrob zrzut|pokaz status|lista zakladek)', line):
        raise ValueError(_EXAMPLE)
    return None


def parse(text):
    """Return None for conversation, otherwise a complete list, never a partial chain."""
    s = text.strip()
    if re.match(r'^/tool(?:\s|$)', s):
        return [_explicit(s)]
    parts = _JOIN.split(s)
    first = _command(parts[0].strip())
    if not first:
        return None
    if len(parts) == 1:
        return [first]
    if len(parts) > 5:
        raise ValueError('Połącz maksymalnie pięć odczytów lub przewinięć.')
    plan = [first] + [_command(p.strip()) for p in parts[1:]]
    if any(not step or step[0] not in _CHAIN for step in plan):
        raise ValueError('Łącz tylko odczyty i przewijanie. Pozostałe polecenia wpisuj osobno.')
    return plan
