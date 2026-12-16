"""Private, read-only CRM advisory planner on the existing Hermes worker.

The authenticated CRM decides which cases and steps may be visible. The pinned
PR63 router selects a workflow candidate only. No dispatch, claims, messages,
payment operations, model calls, new service, or customer text in logs.
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time
from collections import Counter

SERVICE = "srv-dbltdb9srm7s73ec0v00"
BASE = Path("/var/data/msw-hermes")
HOME = BASE / "home"
STATE = HOME / "msw-crm-router-pr63"
RELEASE = "36b03cf1fa0602d44519464ca7f32503f78edf0b6386195ccf2bab01dd4a0527"
SCOPE = "msw:hermes:operations:v1:crm"
PERIOD = 900
INTAKE_REVISION = "msw.crm.intake.pl.v1"
STEPS = {"hold", "waiting", "identity", "location", "category", "verifySent", "verifyAnswer", "search", "review"}
HOLDS = {"hold", "waiting", "identity", "verifySent", "verifyAnswer"}
CODES = {"hold", "unknown", "fitness_equipment", "automotive_seat", "automotive", "seat_unspecified", "furniture_seat", "door_installation", "roofing", "spa", "plumbing", "welding", "locksmith", "electrical", "multiple_or_ambiguous"}
ACTIONS = {"location": "verify_location", "category": "verify_specialty", "search": "review_contractor_search", "review": "review_candidate_availability"}
# Static routing metadata only. A coarse CRM industry code is not proof of
# a qualification, a fault, a service scope or a customer agreement.
# One proposed question, never sent here. Existing CRM dispatch protocol
# requires current thread and version validation before any actual contact.
PROFILES = {
    "fitness_equipment": ("maszyny", "Jakiego urządzenia fitness dotyczy zgłoszenie i czego wymaga serwis?", "serwis urządzeń fitness"),
    "automotive_seat": ("motoryzacja", "Jakiego fotela samochodowego dotyczy zgłoszenie i czego wymaga serwis?", "naprawa foteli samochodowych"),
    "automotive": ("motoryzacja", "Jakiego pojazdu dotyczy zgłoszenie i jaka usługa jest potrzebna?", "serwis samochodowy"),
    "seat_unspecified": ("ogolne", "Czy chodzi o fotel samochodowy, meblowy, urządzenie fitness czy inny rodzaj siedziska?", None),
    "furniture_seat": ("meble", "Jakiego mebla dotyczy zgłoszenie i czego wymaga naprawa?", "serwis mebli i foteli"),
    "door_installation": ("drzwi", "Jakiego rodzaju drzwi dotyczy zgłoszenie i jaki jest zakres prac?", "montaż i serwis drzwi"),
    "roofing": ("dach", "Czy zgłoszenie dotyczy dachu, rynien czy innego elementu i jaki jest zakres prac?", "serwis dachów i rynien"),
    "spa": ("spa", "Czy chodzi o jacuzzi, saunę czy inne urządzenie SPA i jaki jest zakres prac?", "serwis SPA"),
    "plumbing": ("hydraulika", "Jakiej instalacji lub urządzenia dotyczy zgłoszenie i jaka usługa jest potrzebna?", "serwis hydrauliczny"),
    "welding": ("spawanie", "Jaki element, materiał i zakres spawania obejmuje zgłoszenie?", "mobilny spawacz"),
    "locksmith": ("ogolne", "Jakiego rodzaju zamka lub zabezpieczenia dotyczy zgłoszenie i jaki jest zakres prac?", "serwis ślusarski"),
    "electrical": ("elektryka", "Jakiego urządzenia lub instalacji dotyczy zgłoszenie i jaki jest zakres prac?", "serwis elektryczny"),
    "unknown": ("ogolne", "Jakiej usługi i jakiego urządzenia lub elementu dotyczy zgłoszenie?", None),
    "multiple_or_ambiguous": ("ogolne", "Jakiej jednej usługi dotyczy sprawa w pierwszej kolejności?", None),
}
LOCATION_QUESTION = "W jakiej miejscowości (w Warszawie również w jakiej dzielnicy) ma być wykonana usługa?"

QUERY = "Sklasyfikuj zgłoszenie i nadaj priorytet."
ID = re.compile(r"lead:[a-f0-9]{64}\Z")
ENTRY = Path(__file__).resolve()


def require(value):
    if not value:
        raise ValueError("invalid_contract")


def count(n):
    require(type(n) is int and 0 <= n <= 200)
    return n


def crm_ready(client, now):
    status = client.call("status")
    require(status.get("agentId") == "hermes-render-central" and status.get("paused") is False)
    access = status.get("portalAccess")
    if not isinstance(access, dict):
        access = client.call("portals.run", {"op": "status"})
    require(isinstance(access, dict) and access.get("ok") is True and access.get("paused") is False)
    require(isinstance(access.get("stopped"), list) and "crm" not in access["stopped"])
    rows = [r for r in access["portals"] if r.get("portal") == "crm"]
    require(len(rows) == 1 and rows[0].get("configured") is True and rows[0].get("paused") is False)
    latest = next((e for e in rows[0]["events"] if e.get("op") == "auto" and e.get("origin") == "heartbeat" and e.get("status") != "running"), None)
    require(latest and latest.get("status") == "ok" and type(latest.get("finished")) is int
            and -60 <= now - latest["finished"] / 1000 <= 1800)


def workflow_candidate(router):
    r = router(QUERY)
    require(r.get("catalogVersion") == RELEASE and r.get("needsReview") is True
            and r.get("actionsExecuted") is False and r.get("externalCalls") == 0 and r.get("costUsd") == 0)
    require(r.get("status") in {"CANDIDATES_ONLY", "NO_MATCH"})
    matches = r.get("matches")
    require(isinstance(matches, list) and len(matches) <= 1)
    if r["status"] == "NO_MATCH":
        require(not matches)
        return None
    require(len(matches) == 1)
    m = matches[0]
    require(m.get("id") == "ticket-triage" and m.get("pinned") is True and m.get("reviewRequired") is True
            and m.get("actionsExecuted") is False)
    return "ticket-triage"


def intake(step, code, candidate):
    """Emit a local advisory only, with no contact, query or claim authority."""
    out = {"revision": INTAKE_REVISION, "profile": None, "profileVerified": False,
           "nextQuestion": None, "followupQuestion": None, "searchHint": None,
           "searchReady": False, "verifyCurrentThread": True, "contactAllowed": False,
           "reason": "crm_hold" if step in HOLDS else "router_no_match"}
    if step in HOLDS or not candidate:
        return out
    profile, question, hint = PROFILES[code]
    out["profile"] = profile
    if step == "location":
        out.update(nextQuestion=LOCATION_QUESTION, followupQuestion=question,
                   reason="missing_location")
    elif step == "category":
        # The CRM dispatch contract uses this prefix for a missing category.
        out.update(nextQuestion="Jakiej usługi dotyczy zgłoszenie (proszę krótko wskazać przedmiot i zakres prac)?",
                   followupQuestion=question,
                   reason="missing_scope")
    elif step in {"search", "review"} and hint is None:
        # Never suggest a trade based on "fotel" or an ambiguous description.
        out.update(reason="ambiguous_trade")
    elif step == "search":
        # A hint is not a query, nor approval to search/contact. CRM must
        # independently validate location, scope and qualification.
        out.update(searchHint=hint, reason="verify_scope_and_location")
    elif step == "review":
        out.update(reason="verify_specialty_and_availability")
    for key in ("nextQuestion", "followupQuestion"):
        require(out[key] is None or (len(out[key]) <= 180 and out[key].endswith("?")))
    return out



QUOTE_PREPARATION_REVISION = "msw.crm.quote-preparation.pl.v1"
LOCAL_VERSION = "msw-pl-2026-12-15-v1"
# Only fixed synthetic queries. No customer description, lead identifier, address,
# quotation, or private thread is passed to the router.
QUOTE_PROBES = {
    "estimate_intake": ("Przyjmij kosztorys i sprawdź kompletność danych do wyceny", "msw-kosztorys-przyjecie"),
    "welding_intake": ("Przygotuj wywiad i dane do wyceny spawania", "msw-spawanie-wywiad"),
    "welding_safety": ("Oceń bezpieczeństwo i zagrożenia spawania", "msw-spawanie-bezpieczenstwo"),
}
AMBIGUOUS_CODES = {"hold", "unknown", "seat_unspecified", "multiple_or_ambiguous"}

def quote_route(router, probe):
    query, expect = QUOTE_PROBES[probe]
    r = router(query)
    require(r.get("catalogVersion") == RELEASE and r.get("localVersion") == LOCAL_VERSION
            and r.get("status") == "CANDIDATES_ONLY" and r.get("needsReview") is True
            and r.get("actionsExecuted") is False and r.get("externalCalls") == 0 and r.get("costUsd") == 0)
    rows = r.get("matches")
    require(isinstance(rows, list) and len(rows) == 1)
    m = rows[0]
    require(m.get("id") == expect and m.get("sourceKind") == "MSW_LOCAL"
            and m.get("sourceVersion") == LOCAL_VERSION and m.get("pinned") is True
            and m.get("reviewRequired") is True and m.get("actionsExecuted") is False)
    return expect

def quote_preparation(step, code, candidate, router, cache):
    # This is a future readiness checklist, NOT proof the customer asked for
    # a quote, nor an actual estimate/specialist assignment. The CRM projection
    # supplies only location/industry/step, not the customer's quotation intent.
    out = {"revision": QUOTE_PREPARATION_REVISION, "state": "NOT_ELIGIBLE",
           "candidateIds": [], "quoteRequestVerified": False, "locationVerified": False,
           "scopeVerified": False, "priceApproved": False, "assignmentAllowed": False,
           "contactAllowed": False, "actionsExecuted": False, "reviewRequired": True,
           "requiredBeforeUse": ["verify_current_thread", "verify_location", "verify_scope",
                                 "verify_explicit_quote_request", "review_price_and_safety"]}
    if step in HOLDS or not candidate or code in AMBIGUOUS_CODES:
        return out
    probes = ("welding_intake", "welding_safety") if code == "welding" else ("estimate_intake",)
    for probe in probes:
        if probe not in cache:
            try:
                cache[probe] = quote_route(router, probe)
            except Exception:
                # A failure of optional quote preparation cannot invalidate the
                # already-proven intake plan; fail closed only for this branch.
                cache[probe] = None
    ids = [cache[p] for p in probes]
    if any(v is None for v in ids):
        out["state"] = "HOLD_ROUTER"
        return out
    out.update(state="CONDITIONAL_ONLY", candidateIds=ids)
    return out

def plan(matching, router, now):
    require(matching.get("ok") is True and matching.get("scope") == SCOPE and matching.get("sent") is False)
    coverage = matching["coverage"]
    total, scanned = count(coverage["total"]), count(coverage["scanned"])
    require(scanned == total)
    visible = matching["rows"]
    require(isinstance(visible, list) and len(visible) <= 200)
    active = [r["leadId"] for r in visible if r.get("active") is True]
    require(all(isinstance(x, str) and ID.fullmatch(x) for x in active) and len(set(active)) == len(active) == total)
    r = matching["routing"]
    require(set(r) == {"state", "rows", "missing", "advisoryOnly", "actionsExecuted"} and r["state"] == "ready"
            and count(r["missing"]) == 0 and r["advisoryOnly"] is True and r["actionsExecuted"] is False)
    rows = r["rows"]
    require(isinstance(rows, list) and len(rows) == total)
    seen = set()
    for x in rows:
        require(set(x) == {"leadId", "step", "code"} and x["leadId"] in active and x["leadId"] not in seen
                and x["step"] in STEPS and x["code"] in CODES and ((x["step"] in HOLDS) == (x["code"] == "hold")))
        seen.add(x["leadId"])
    require(seen == set(active))
    candidate = workflow_candidate(router) if any(x["step"] not in HOLDS for x in rows) else None
    plans = []
    quote_cache = {}
    for x in rows:
        locked = x["step"] in HOLDS
        preparation = intake(x["step"], x["code"], candidate)
        ambiguous = preparation["reason"] == "ambiguous_trade"
        preparation["quotePreparation"] = quote_preparation(x["step"], x["code"], candidate, router, quote_cache)
        # A location/industry code is not enough evidence for a specialist
        # procedure. Even a workflow match never grants assignment or dispatch.
        plans.append({"leadId": x["leadId"], "step": x["step"], "code": x["code"],
                      "state": "HOLD" if locked or ambiguous or not candidate else "ADVISORY_ONLY",
                      "nextStep": "preserve_crm_hold" if locked else "verify_specialty" if ambiguous else ACTIONS[x["step"]] if candidate else "review_router_no_match",
                      "workflowId": None if locked else candidate,
                      "specialistStatus": "NO_MATCH", "assignmentAllowed": False, "intake": preparation})
    return {"schema": "msw.crm.router.pr63.v1", "state": "ready", "at": int(now), "expiresAt": int(now) + PERIOD,
            "catalogVersion": RELEASE, "plans": plans, "advisoryOnly": True, "actionsExecuted": False,
            "externalModelCalls": 0, "costUsd": 0}


def coverage_gap(snapshot):
    """Identify a count mismatch without forwarding any case details to diagnostics."""
    if not (snapshot.get("ok") is True and snapshot.get("scope") == SCOPE
            and snapshot.get("sent") is False):
        return False
    coverage, routing, rows = snapshot["coverage"], snapshot["routing"], snapshot["rows"]
    total = count(coverage["total"])
    active = [r["leadId"] for r in rows if r.get("active") is True]
    routed = [r["leadId"] for r in routing["rows"]]
    return (count(coverage["scanned"]) == total and routing["state"] == "ready"
            and routing["advisoryOnly"] is True and routing["actionsExecuted"] is False
            and count(routing["missing"]) == 0 and len(rows) <= 200
            and all(type(r.get("active")) is bool for r in rows)
            and all(type(x) is str and ID.fullmatch(x) for x in active)
            and set(active) == set(routed) and len(active) == len(set(active)) == len(routed) < total)


def _assignments(client):
    return client.call("portals.run", {"op": "assignments", "portal": "crm", "args": {}})


def _temporary(exc):
    # The portal maps read conflicts and upstream timeouts to 409. Never
    # retry auth failures, pauses, rate limits, validation or non-read operations.
    return (isinstance(exc, (TimeoutError, ConnectionError)) or
            (type(exc).__name__ == "PanelError" and getattr(exc, "status", None) in (409, 500, 502, 503, 504)))


def read_cycle(client, router, clock=time.time):
    crm_ready(client, clock())
    try:
        matching = _assignments(client)
    except Exception as first:
        if not _temporary(first):
            raise
        time.sleep(8)
        crm_ready(client, clock())
        try:
            matching = _assignments(client)
        except Exception as second:
            if not _temporary(second):
                raise
            crm_ready(client, clock())
            return dict(hold(clock()), diagnostic="read_unavailable")
    if coverage_gap(matching):
        crm_ready(client, clock())
        # Preserve the closed, immediately expired CRM state. Only the fact of
        # a count discrepancy is fresh enough for independent synthetic tests.
        result = hold(clock())
        result["diagnostic"] = "count_mismatch"
        return result
    result = plan(matching, router, clock())
    crm_ready(client, clock())
    return result


def hold(now):
    return {"schema": "msw.crm.router.pr63.v1", "state": "hold", "at": int(now), "expiresAt": int(now),
            "catalogVersion": RELEASE, "plans": [], "advisoryOnly": True, "actionsExecuted": False,
            "externalModelCalls": 0, "costUsd": 0}


def summary(value):
    plans = value["plans"]
    return {"state": value["state"], "at": value["at"], "catalogVersion": RELEASE, "total": len(plans),
            "coverageGap": value.get("diagnostic") == "count_mismatch",
            "readUnavailable": value.get("diagnostic") == "read_unavailable",
            "advisory": sum(x["state"] == "ADVISORY_ONLY" for x in plans),
            "held": sum(x["state"] == "HOLD" for x in plans),
            "specialistNoMatch": sum(x["specialistStatus"] == "NO_MATCH" for x in plans),
            "steps": dict(Counter(x["step"] for x in plans)),
            "intakeRevision": INTAKE_REVISION,
            "clarificationDrafts": sum(bool(x["intake"]["nextQuestion"]) for x in plans),
            "ambiguousSeat": sum(x["code"] == "seat_unspecified" for x in plans),
            "searchHints": sum(bool(x["intake"]["searchHint"]) for x in plans),
            "quotePreparationRevision": QUOTE_PREPARATION_REVISION,
            "quotePreparationConditional": sum(x["intake"]["quotePreparation"]["state"] == "CONDITIONAL_ONLY" for x in plans),
            "quotePreparationHeld": sum(x["intake"]["quotePreparation"]["state"] == "HOLD_ROUTER" for x in plans),
            "quotePreparationIds": sorted({i for x in plans for i in x["intake"]["quotePreparation"]["candidateIds"]}),
            "quoteRequestsVerified": 0,
            "contactAllowed": False,
            "workflowIds": sorted({x["workflowId"] for x in plans if x["workflowId"]}),
            "advisoryOnly": True, "actionsExecuted": False, "externalModelCalls": 0, "costUsd": 0}


def safe_dir(p):
    require(p.resolve() == p)
    s = p.lstat()
    require(stat.S_ISDIR(s.st_mode) and s.st_uid == os.geteuid() and not s.st_mode & 0o022)


def prepare_state():
    safe_dir(HOME)
    STATE.mkdir(mode=0o700, exist_ok=True)
    safe_dir(STATE)
    require(not STATE.stat().st_mode & 0o077)


def save(path, value):
    safe_dir(path.parent)
    if os.path.lexists(path):
        s = path.lstat()
        require(stat.S_ISREG(s.st_mode) and s.st_uid == os.geteuid() and s.st_nlink == 1 and not s.st_mode & 0o077)
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    fd, temp = tempfile.mkstemp(prefix=".plan-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw); stream.flush(); os.fsync(stream.fileno())
        os.replace(temp, path)
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
            require(stream.read() == raw)
        return hashlib.sha256(raw).hexdigest()
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def run_live():
    # The existing private panel client and pinned PR63 adapter provide the
    # authorized read and local deterministic candidate selection.
    root = ENTRY.parents[1]
    sys.path.insert(0, str(root))
    from msw_engine.hermes_operator_native import read
    from msw_engine.router_pr63_entry.plugin import _route
    link = BASE / "msw-ai-registry"
    safe_dir(link)
    read(link / "hermes_panel_client.py")
    sys.path.insert(0, str(link))
    # The prior worker launch can inherit a different HOME; bind only this
    # read-only subprocess to the authorized production Hermes profile.
    os.environ["HERMES_HOME"] = str(HOME)
    from hermes_constants import get_hermes_home
    require(Path(get_hermes_home()).resolve() == HOME)
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        from hermes_panel_client import Client
        return read_cycle(Client(), lambda q: _route(q, HOME))


def process_start(pid):
    # Linux process identity survives exec but detects exit and PID reuse.
    try:
        s = Path("/proc") / str(pid) / "stat"
        fields = s.read_text().rsplit(")", 1)[1].split()
        return fields[19] if fields[0] != "Z" else None
    except (OSError, IndexError):
        return None


def one():
    try:
        value = run_live()
    except Exception as exc:
        value = hold(time.time())
        status = getattr(exc, "status", None)
        code = status if type(status) is int and 400 <= status < 600 else None
        print("MSW_CRM_ROUTER READ_HOLD " + json.dumps({"http":code,"type":type(exc).__name__}), flush=True)
    digest = save(STATE / "latest.json", value)
    print("MSW_CRM_ROUTER PLAN " + json.dumps({**summary(value), "receiptSha256": digest, "readbackVerified": True}, sort_keys=True), flush=True)


def loop(pid, birth):
    require(pid > 1 and process_start(pid) == birth)
    lock = os.open(STATE / "cycle.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        s = os.fstat(lock)
        require(stat.S_ISREG(s.st_mode) and s.st_uid == os.geteuid() and s.st_nlink == 1 and not s.st_mode & 0o077)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("MSW_CRM_ROUTER HOLD already_running", flush=True)
            return
        print("MSW_CRM_ROUTER START " + json.dumps({"periodSeconds": PERIOD, "advisoryOnly": True, "actionsExecuted": False, "newService": False}), flush=True)
        # Stagger the first poll from the operator inventory on worker startup.
        time.sleep(15)
        while process_start(pid) == birth:
            start = time.monotonic()
            try:
                # A bounded subprocess isolates the panel client's I/O and avoids
                # an unresponsive connector holding this worker's sole cycle lock.
                r = subprocess.run([sys.executable, "-I", "-B", "-u", str(ENTRY), "--once"],
                                   stdin=subprocess.DEVNULL, timeout=100, check=False)
                require(r.returncode == 0)
            except Exception:
                value = hold(time.time())
                digest = save(STATE / "latest.json", value)
                print("MSW_CRM_ROUTER PLAN " + json.dumps({**summary(value), "receiptSha256": digest, "readbackVerified": True}, sort_keys=True), flush=True)
            # Bound learning separately. Failure must not replace the real CRM plan.
            if process_start(pid) == birth and os.getenv("MSW_GROWTH_DISABLED", "0") == "0":
                try:
                    growth = ENTRY.with_name("growth_cycle.py")
                    require(growth.is_file() and growth.resolve() == growth)
                    subprocess.run([sys.executable, "-I", "-B", "-u", str(growth)],
                                   stdin=subprocess.DEVNULL, timeout=330, check=False)
                except Exception as exc:
                    print("MSW_GROWTH_V1 HOLD " + type(exc).__name__, flush=True)
            while process_start(pid) == birth and time.monotonic() - start < PERIOD:
                time.sleep(min(5, max(0, PERIOD - (time.monotonic() - start))))
    finally:
        os.close(lock)


def main(argv):
    require(os.getenv("RENDER_SERVICE_ID") == SERVICE and os.getenv("MSW_HERMES_POLICY_ENABLED") == "1")
    os.umask(0o077)
    prepare_state()
    if argv == ["--once"]:
        one()
    elif len(argv) == 3 and argv[0] == "--loop":
        loop(int(argv[1]), argv[2])
    else:
        raise ValueError("invalid_arguments")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Exception as exc:
        print("MSW_CRM_ROUTER HOLD " + type(exc).__name__, flush=True)
        sys.exit(1)
