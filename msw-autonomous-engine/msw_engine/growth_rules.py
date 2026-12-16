"""Learn a bounded, local troubleshooting procedure from observed signal combinations.

The compiler only emits reviewed Polish fragments. Neither reports, logs nor
ChatGPT supply executable code, free-form skill text, URLs or permissions.
"""
from datetime import datetime
import hashlib
import itertools

# Key, priority, condition, evidence to collect before deciding anything.
LESSONS = {
    "MAIL": (100, "Niepewne doręczenie",
             "Porównaj stan nadania z potwierdzeniem w tym samym wątku. Brak dowodu pozostawia sprawę wstrzymaną. Nie ponawiaj wysyłki."),
    "ROUTER": (90, "Nieudana próba doboru instrukcji",
               "Sprawdź wersję katalogu i identyfikator kandydata na przykładzie syntetycznym. Odłóż zależny krok do czasu poprawnego testu."),
    "INTAKE": (80, "Nierozpoznana kategoria",
               "Oddziel braki lokalizacji od braków opisu. W szkicu zacznij od jednego pytania o rodzaj urządzenia i zakres usługi."),
    "CHAIR": (75, "Niejednoznaczny rodzaj siedziska",
              "Rozróżnij mebel, fotel samochodowy i sprzęt fitness. Dla mebla sprawdź w opisie rodzaj mechanizmu i objaw. Nie zakładaj branży z samego słowa fotel."),
    "MATCH": (70, "Brak przypisania wykonawcy",
              "Policz osobno sprawy bez danych i sprawy gotowe do sprawdzenia dostępności. Nie zaliczaj oczekiwania ani blokady do odmów."),
    "FRESH": (65, "Nieaktualne pomiary",
              "Oddziel brak świeżej próbki od błędu usługi. Do porównań użyj wyłącznie potwierdzonych pomiarów z tego samego okresu."),
    "MODEL": (55, "Niedostępna trasa modelu",
              "Porównaj stan trasy z ostatnią próbą i rozróżnij dostęp do planu od dostępu API. Nie wywołuj modelu. Kontynuuj lokalne testy deterministyczne."),
    "WAIT": (40, "Oczekiwanie na odpowiedź",
             "Rozdziel oczekiwanie od potwierdzonej odpowiedzi i od HOLD. Przed zmianą etapu wymagaj dowodu z właściwego wątku."),
    "SCOPE": (35, "Brak zakresu prac",
              "Sprawdź w szkicu, czy znane są lokalizacja, przedmiot i oczekiwany efekt. Nie zgaduj ceny ani terminu."),
}
# Side effects never depend on the presence, order or ranking of these rules.
PAIRS = {
    ("MAIL", "WAIT"): "Najpierw ustal, czy wiadomość wyszła. Dopiero przy potwierdzonym nadaniu można mierzyć czas oczekiwania.",
    ("INTAKE", "MATCH"): "Porównaj udział nieznanych kategorii i przypisań dla tej samej grupy. Sprawdź kategorię przed oceną skuteczności dopasowania.",
    ("FRESH", "MODEL"): "Sprawdź wiek pomiaru dla konkretnej trasy. Nie wyciągaj wniosków z łącznej liczby błędów.",
    ("CHAIR", "INTAKE"): "Dla siedzisk porównaj odsetek rozpoznanych typów przed doprecyzowaniem i po nim.",
    ("MODEL", "ROUTER"): "Sprawdź dopasowanie na stałym przykładzie bez modelu, aby oddzielić awarię katalogu od awarii dostawcy.",
}
HEADER = """---
name: msw-rozwoj-operacyjny
description: Diagnozuj powtarzające się wyjątki MSW, braki danych, dobór procedur i wyniki testów Hermesa.
---

# Jak sprawdzać wyjątki w MSW

Stosuj tylko rozdziały pasujące do bieżących, potwierdzonych objawów.
Sprawdź STOP, HOLD, uprawnienia i świeżość danych. Przy blokadzie zatrzymaj dany krok.
To procedura analityczna. Nie daje zgody na kontakt, przypisanie, publikację, płatność, instalację ani zmianę konfiguracji.
Rozdziel obserwację, próbę na danych fikcyjnych i potwierdzony wynik na serwerze.
"""


def ensure(ok, why):
    if not ok:
        raise ValueError(why)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def age(value, now):
    if not isinstance(value, str):
        return float("inf")
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo:
            return now - dt.timestamp()
    except (ValueError, OverflowError, OSError):
        pass
    return float("inf")


def valid_count(v):
    return type(v) is int and 0 <= v <= 1000000


def observe(status, crm, now):
    """No identifiers, input text or per-case records are retained."""
    signals = set()
    if crm is not None:
        for key, code in (("verifySent", "MAIL"), ("waiting", "WAIT"),
                          ("category", "SCOPE"), ("location", "SCOPE")):
            if crm["steps"].get(key, 0) > 0:
                signals.add(code)
        if crm["ambiguousSeat"]:
            signals.add("CHAIR")
        if crm["quotePreparationHeld"]:
            signals.add("ROUTER")
    business = status.get("businessLearning") or {}
    if (business.get("received") is True and business.get("state") == "ACTIVE"
            and -60 <= age(business.get("at"), now) < 26*3600):
        b = business.get("latest") or {}
        total, assigned, unknown = (b.get(k) for k in ("leads", "assigned", "unknown"))
        if all(map(valid_count, (total, assigned, unknown))) and max(assigned, unknown) <= total:
            if unknown:
                signals.add("INTAKE")
            if total > assigned:
                signals.add("MATCH")
        for group in business.get("groups", []):
            if (group.get("topic") == "chair_mechanism" and valid_count(group.get("unknown"))
                    and valid_count(group.get("leads")) and 0 < group["unknown"] <= group["leads"]):
                signals.add("CHAIR")
    api = status.get("apiSync") or {}
    if api.get("paused") is False and api.get("stale") is True:
        signals.add("FRESH")
    links = status.get("links") or {}
    if links.get("paused") is False and -60 <= age(links.get("at"), now) <= 3600:
        if any(x.get("id") in ("openai", "nous-chatgpt-plan", "openrouter")
               and x.get("state") == "BLOCKED" and x.get("callable") is False
               for x in links.get("rows", [])):
            signals.add("MODEL")
    return sorted(signals)


def candidates(signals):
    return {(code,) for code in signals} | {pair for pair in PAIRS if set(pair) <= set(signals)}


def compile_skill(rules):
    ensure(len(rules) <= len(LESSONS) + len(PAIRS) and len(set(rules)) == len(rules), "rule_count")
    out = [HEADER]
    for key in rules:
        if key in PAIRS:
            ensure(all((v,) in rules for v in key), "missing_parent")
            out.append("## " + " oraz ".join(LESSONS[v][1] for v in key) + "\n\n" + PAIRS[key])
        else:
            ensure(len(key) == 1 and key[0] in LESSONS, "rule_id")
            _, name, body = LESSONS[key[0]]
            out.append(f"## {name}\n\n{body}")
    return ("\n\n".join(out) + "\n").encode()


def select(rules, signals):
    return [k for k in rules if all(code in signals for code in k)]


def verify(old, new, active):
    """Exhaustively check every signal combination, including unrelated inputs."""
    raw = compile_skill(new)
    ensure(raw.count(b"\n## ") == len(new) and len(raw) < 24000, "shape")
    hits = 0
    for bits in itertools.product((False, True), repeat=len(LESSONS)):
        case = set(itertools.compress(LESSONS, bits))
        result = select(new, case)
        ensure(set(result) == candidates(case).intersection(new), "false_match")
        ensure(set(select(old, case)) <= set(result), "regression")
        hits += 1
    gain = len(select(new, active)) - len(select(old, active))
    ensure(gain == int(new != old), "no_gain")
    return hits, gain


def learn(rules, history, active):
    """Prefer recurring unmet demand, add at most one rule per observation."""
    ensure(not set(active) - LESSONS.keys(), "unexpected_signal")
    options = candidates(active).difference(rules)
    options = [k for k in options if len(k) == 1 or all((v,) in rules for v in k)]

    def weight(key):
        repeats = sum(set(key).issubset(sample) for sample in history[-24:])
        return (int(key == ("MAIL",)), min(LESSONS[c][0] for c in key) + min(repeats, 12)*4, key)

    new = rules + [max(options, key=weight)] if options else rules
    tests, gain = verify(rules, new, active)
    return new, tests, gain
