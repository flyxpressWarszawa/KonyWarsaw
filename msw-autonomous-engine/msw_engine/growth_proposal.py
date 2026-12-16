"""Portfolio-level diagnostic proposals. No contact or assignment authority."""
from msw_engine.growth_compiler import MAX_RULES, SIGNALS, validate

_STEP = {"verifySent": "MAIL", "waiting": "WAIT", "hold": "HOLD", "identity": "HOLD",
         "verifyAnswer": "HOLD", "location": "LOCATION", "category": "CATEGORY",
         "search": "SEARCH", "review": "REVIEW"}
_BIT = {key: 1 << i for i, key in enumerate(SIGNALS)}
_PRIORITY = ("MAIL", "HOLD", "LOCATION", "CATEGORY", "AMBIGUOUS", "ROUTER",
             "WAIT", "SEARCH", "REVIEW", "MODEL")
# Diagnostic comparisons only. Co-occurrence never establishes a link between cases.
_CONTEXT = {
    ("MAIL", "WAIT"): "Oddziel brak dowodu nadania od oczekiwania po potwierdzonym nadaniu. Porównaj liczebność obu grup.",
    ("WAIT", "HOLD"): "Sprawdź, czy licznik oczekujących pomija sprawy z blokadą lub z trwającą weryfikacją.",
    ("LOCATION", "CATEGORY"): "Policz osobno braki miejscowości i opisu usługi. Sprawdź, czy szkice zawierają właściwe pytanie dla każdego etapu.",
    ("AMBIGUOUS", "CATEGORY"): "Sprawdź osobno sprawy bez określonej usługi i te, w których opis pasuje do kilku branż.",
    ("SEARCH", "AMBIGUOUS"): "Sprawdź na przykładzie syntetycznym, czy niejednoznaczna branża wyklucza sugestię fachowca.",
    ("REVIEW", "SEARCH"): "Oddziel sprawdzanie dostępności od szukania kandydatów. Kandydat nie oznacza potwierdzonego terminu.",
    ("ROUTER", "MODEL"): "Sprawdź zgodność liczby skanowanych spraw, aktywnych wpisów i przypisanych etapów. Przy rozbieżności pozostaw obsługę wstrzymaną. Wykonaj lokalny test na fikcyjnym przykładzie. Oceń osobno dostępność modelu.",
}
_GUIDE = {
    "MAIL": ("niepewne nadanie", "Sprawdź dowód nadania w odpowiednim wątku. Nie ponawiaj wysyłki."),
    "WAIT": ("oczekiwanie", "Sprawdź, od kiedy trwa oczekiwanie. Nie klasyfikuj braku odpowiedzi jako odmowy."),
    "HOLD": ("blokada lub weryfikacja", "Rozdziel blokadę, kontrolę tożsamości i weryfikację odpowiedzi. Zachowaj wszystkie ograniczenia."),
    "LOCATION": ("brak miejscowości", "Sprawdź, czy szkic dotyczy miejscowości, a w Warszawie również dzielnicy. Nie zgaduj adresu."),
    "CATEGORY": ("brak zakresu", "Sprawdź, czy szkic pyta o przedmiot i zakres usługi."),
    "SEARCH": ("etap poszukiwania", "Sprawdź kompletność informacji o miejscowości i specjalizacji przed oceną dopasowania."),
    "REVIEW": ("ocena kandydatów", "Rozdziel zgodność specjalizacji, dostępność i potwierdzony termin."),
    "AMBIGUOUS": ("niejasna branża", "Sprawdź, czy opis pozwala wybrać jedną branżę. Przy wątpliwościach zachowaj blokadę dopasowania."),
    "ROUTER": ("problem z przypisaniem etapu lub procedury", "Porównaj liczby spraw i etapów oraz wersję katalogu. Zachowaj blokadę do czasu potwierdzenia spójności."),
    "MODEL": ("niedostępny model", "Porównaj ostatni potwierdzony wynik i stan dostawcy. Nie wywołuj modelu."),
}


def observe(plan, signals):
    """Project a verified CRM plan into bits without persisting rows or identifiers."""
    if plan.get("state", "ready") != "ready" or plan.get("actionsExecuted", False) is not False:
        raise ValueError("unusable_plan")
    keys = {"MODEL", "ROUTER"}.intersection(signals)
    for row in plan["plans"]:
        # Waiting and uncertain sending have their own CRM steps, even when state=HOLD.
        keys.add(_STEP[row["step"]])
        info = row.get("intake") or {}
        if row.get("code") in ("unknown", "multiple_or_ambiguous", "seat_unspecified"):
            keys.add("AMBIGUOUS")
        if (row.get("nextStep") == "review_router_no_match" or info.get("reason") == "router_no_match"
                or (info.get("quotePreparation") or {}).get("state") == "HOLD_ROUTER"):
            keys.add("ROUTER")
    return sum(_BIT[k] for k in keys)


def propose(mask, previous_masks, clauses):
    """Close basic coverage gaps first, then learn recurring related comparisons."""
    validate(clauses)
    recent = previous_masks[-24:]
    if any(type(m) is not int or not 0 <= m < 1 << len(SIGNALS) for m in [mask, *recent]):
        raise ValueError("mask")
    if len(clauses) >= MAX_RULES:
        return None
    existing = {tuple(c) for c in clauses}
    # Base rules are unconditional with respect to the other portfolio signals.
    for key in _PRIORITY:
        basic = (_BIT[key], 0, SIGNALS.index(key))
        covered = any(focus == basic[2] and mask & (need | avoid) == need
                      for need, avoid, focus in clauses)
        if mask & _BIT[key] and basic not in existing and not covered:
            return list(basic)
    options = []
    for focus, other in _CONTEXT:
        bits = _BIT[focus] | _BIT[other]
        pair = (bits, 0, SIGNALS.index(focus))
        repeats = sum((m & bits) == bits for m in recent)
        # A specialized comparison already covering this observation must
        # not prompt another copy of the same draft every round.
        covered = any(idx == pair[2] and need & bits == bits
                      and mask & (need | avoid) == need for need, avoid, idx in clauses)
        if repeats and mask & bits == bits and not covered:
            options.append((repeats, -_PRIORITY.index(focus), pair))
    return list(max(options)[2]) if options else None


def supported_refinement(seed, fixed):
    """A positive context can narrow a new singleton only to a reviewed pair."""
    focus = SIGNALS[seed[2]]
    return (seed == [_BIT[focus], 0, seed[2]]
            and any(a == focus and fixed == [_BIT[a] | _BIT[b], 0, seed[2]]
                    for a, b in _CONTEXT))


def boundary(mask, clauses, tests):
    """Offer one new one-bit contrast, first in isolation, then in context."""
    validate(clauses)
    options = []
    for i, (need, avoid, focus) in enumerate(clauses):
        if mask & (need | avoid) != need:
            continue
        yes, no = tests[i]
        for hit in dict.fromkeys((need, mask)):
            for n in range(len(SIGNALS)):
                bit = 1 << n
                if not (need | avoid) & bit:
                    continue
                miss = hit ^ bit
                if (hit in yes and miss in no or len(yes) + (hit not in yes) > 32
                        or len(no) + (miss not in no) > 32):
                    continue
                # Exercise untested literals before repeating them with different surroundings.
                covered = any((row ^ bit) in no for row in yes)
                options.append((covered, len(yes)+len(no), hit != need, i, n, hit, miss))
    if not options:
        return None
    _, _, _, i, _, hit, miss = min(options)
    return dict(index=i, rule=clauses[i], hit=hit, miss=miss)


def render(clauses, active_indices):
    """Emit only reviewed local text. Prefer the most specific match per focus."""
    validate(clauses)
    chosen = {}
    for i in active_indices:
        if type(i) is not int or not 0 <= i < len(clauses):
            raise ValueError("index")
        required, forbidden, focus = clauses[i]
        key = SIGNALS[focus]
        score = ((required | forbidden).bit_count(), -i)
        if key not in chosen or score > chosen[key][0]:
            chosen[key] = (score, required, forbidden)
    lines = ["## Kontrole dla bieżącego zestawu zgłoszeń",
             "Sygnały mogą dotyczyć różnych spraw. Sprawdź aktualność danych. "
             "Przestrzegaj STOP i HOLD. Nie wysyłaj wiadomości, nie przypisuj wykonawców i nie zmieniaj statusów."]
    checks = []
    for key in _PRIORITY:
        if key not in chosen:
            continue
        _, required, forbidden = chosen[key]
        others = [k for k in SIGNALS if k != key and required & _BIT[k]]
        labels = [_GUIDE[k][0] for k in [key, *others]]
        absent = [_GUIDE[k][0] for k in SIGNALS if forbidden & _BIT[k]]
        condition = ", ".join(labels)
        if absent:
            condition += " (bez sygnałów „" + "”, „".join(absent) + "”)"
        hint = _CONTEXT.get((key, *others), _GUIDE[key][1])
        checks.append(f"- **{condition}** — {hint}")
        if len(checks) == 6:
            break
    lines.append("\n".join(checks) if checks else "Brak pasujących reguł w tym pomiarze.")
    return "\n\n".join(lines) + "\n"
