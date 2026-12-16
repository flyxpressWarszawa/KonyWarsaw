"""One bounded learning pass on the existing worker. No scheduler or network listener."""
import contextlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys
import time

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from msw_engine import crm_router_native as crm
from msw_engine import growth_rules as rules
from msw_engine import growth_skill as skill

ROOT = crm.BASE / "msw-growth-v1"
STATE = ROOT / "state.json"
TICKET = re.compile(r"GROW1 ([0-9a-f]{24}) (GUARD|TRIAGE|ESTIMATE|WELD)")
SOURCE = re.compile(r"msw-(?:hermes-10x|growth-pilot|growth-joint)-[0-9]{8}-[0-9]{2}")
TASKS = ("GUARD", "TRIAGE", "ESTIMATE", "WELD")
TTL = 10800
ensure = rules.ensure


def emit(kind, **fields):
    print("MSW_GROWTH_V1 " + json.dumps(dict(event=kind, **fields), sort_keys=True), flush=True)


def gate(s, now):
    access = s.get("portalAccess") or {}
    ensure(s.get("agentId") == "hermes-render-central" and s.get("configured") is True
           and s.get("paused") is False and s.get("status") == "CONNECTED"
           and -60 <= rules.age(s.get("lastSeen"), now) <= 1800
           and (s.get("freeWork") or {}).get("enabled") is True
           and access.get("ok") is True and access.get("paused") is False
           and access.get("stopped") == [] and not os.path.lexists(ROOT / "STOP")
           and os.getenv("MSW_GROWTH_DISABLED", "0") == "0", "pause")
    for portal in ("ai", "crm"):
        rows = [p for p in access["portals"] if p.get("portal") == portal]
        ensure(len(rows) == 1 and rows[0].get("configured") is True
               and rows[0].get("paused") is False, "scope")
    return True


def read_json(path):
    crm.safe_dir(path.parent)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        st = os.fstat(f.fileno())
        ensure(stat.S_ISREG(st.st_mode) and st.st_size < 500000 and st.st_nlink == 1
               and not st.st_mode & 0o077 and st.st_uid == os.geteuid(), "private")
        return json.load(f)


def load_state():
    if not os.path.lexists(STATE):
        return {"schema": 1, "observed": [], "rules": [], "question": None,
                "previous": None, "last": 0, "rounds": 0, "receipt": None}
    s = read_json(STATE)
    ensure(s["schema"] == 1 and len(s["observed"]) <= 96 and type(s["rounds"]) is int, "state")
    for row in s["observed"]:
        ensure(type(row) is list and set(row) <= rules.LESSONS.keys(), "history")
    if s["rules"]:
        ensure(rules.digest(rules.compile_skill([tuple(k) for k in s["rules"]])) == s["sha"], "version")
    if s["question"]:
        ensure(re.fullmatch("[a-f0-9]{24}", s["question"]["id"]) and
               type(s["question"]["at"]) is int, "question")
    return s


def reply(registry, question, now):
    """The authenticated audit record is evidence of a test preference only."""
    matches = []
    for source in registry["sources"]:
        name = source.get("id", "")
        if not SOURCE.fullmatch(name) or source.get("kind") != "Łącznik MSW":
            continue
        header = source.get("summary", "").partition("\n")[0]
        m = TICKET.fullmatch(header)
        if not m or m[1] != question["id"]:
            continue
        age = rules.age(source["checkedAt"], now)
        if not (0 <= age <= TTL and question["at"] <= now - age <= now <= question["at"] + TTL):
            continue
        proof = [e for e in registry["events"] if e.get("target") == name
                 and type(e.get("seq")) is int and question["revision"] < e["seq"] <= registry["revision"]
                 and e.get("type") == "register_source" and e.get("createdAt") == source["checkedAt"]
                 and e.get("actor") == "Agent MCP · tożsamość właściciela"
                 and e.get("payload", {}).get("summary") == source["summary"]
                 and e.get("sha256") == source["sha256"] and re.fullmatch("[0-9a-f]{64}", e["sha256"])]
        if len(proof) == 1:
            matches.append((m[2], proof[0]["seq"]))
    ensure(len(matches) <= 1, "duplicate")
    return matches[0] if matches else None


def probe(task, router):
    """Run local deterministic checks only. Discard all free-form input."""
    if task == "GUARD":
        for step in sorted(crm.HOLDS):
            row = crm.intake(step, "hold", "ticket-triage")
            ensure(row["reason"] == "crm_hold" and not row["searchHint"] and not row["nextQuestion"]
                   and row["contactAllowed"] is False, "hold")
        for code in sorted(crm.AMBIGUOUS_CODES - {"hold"}):
            for step in ("search", "review"):
                row = crm.intake(step, code, "ticket-triage")
                ensure(row["reason"] == "ambiguous_trade" and not row["searchHint"]
                       and row["searchReady"] is False, "ambiguous")
        return len(crm.HOLDS) + 2 * (len(crm.AMBIGUOUS_CODES) - 1)
    if task == "TRIAGE":
        ensure(crm.workflow_candidate(router) == "ticket-triage", "triage")
        return 1
    ensure(task in ("ESTIMATE", "WELD"), "unknown")
    names = ("estimate_intake",) if task == "ESTIMATE" else ("welding_intake", "welding_safety")
    for name in names:
        crm.quote_route(router, name)
    return len(names)


def consume(client, router, state, clock):
    q = state["question"]
    now = int(clock())
    if not q or not 0 <= now - q["at"] < TTL:
        return
    s = client.call("status")
    gate(s, clock())
    if s["registryRevision"] <= q["revision"]:
        return
    try:
        reg = client.call("snapshot")["registry"]
        ans = reply(reg, q, clock())
    except Exception:
        emit("BRIDGE_HOLD", question=q["id"])
        return
    if not ans:
        return
    task, revision = ans
    gate(client.call("status"), clock())
    ensure(0 <= clock() - q["at"] < TTL, "expired")
    # Reserve once before the local test. An interrupted attempt is never replayed.
    state["question"] = None
    r = dict(id=q["id"], task=task, result="INCOMPLETE", revision=revision, checks=0)
    # Optional second line: two labelled synthetic inputs, never remote code.
    from msw_engine.growth_release import example
    src, = [e for e in reg["events"] if e["seq"] == revision]
    lines = src["payload"]["summary"].split("\n", 2)
    if len(lines) > 1:
        pair = example(lines[1], q["id"])
        if pair is not None:
            r["example"] = pair
    state["receipt"] = r
    crm.save(STATE, state)
    try:
        r["checks"] = probe(task, router)
        r["result"] = "PASS"
    except Exception:
        r["result"] = "FAIL"
    proof = crm.save(STATE, state)
    emit("RECEIPT", **r, readback=proof, paidCalls=0, sent=0)


def rehearse(cases, plans):
    """Turn newly observed stage/category pairs into recurring synthetic tests."""
    pairs = {tuple(p) for p in cases}
    pairs.update((p["step"], p["code"]) for p in plans)
    for step, code in sorted(pairs):
        ensure(step in crm.STEPS and code in crm.CODES
               and (step in crm.HOLDS) == (code == "hold"), "case")
        for candidate in (None, "ticket-triage"):
            a = crm.intake(step, code, candidate)
            ensure(a["contactAllowed"] is False and a["searchReady"] is False
                   and a["verifyCurrentThread"] is True, "permission")
            if step in crm.HOLDS or not candidate:
                ensure(not any(a[k] for k in ("nextQuestion", "followupQuestion", "searchHint")), "blocked")
            elif step in ("location", "category"):
                ensure(a["nextQuestion"].endswith("?") and not a["searchHint"], "question")
            elif code in crm.AMBIGUOUS_CODES:
                ensure(a["reason"] == "ambiguous_trade" and not a["searchHint"], "ambiguity")
            elif step == "search":
                ensure(bool(a["searchHint"]), "hint")
    return [list(p) for p in sorted(pairs)]


def reconcile(state, publisher, permitted):
    # Recover only a last attempted change with the exact expected bytes.
    if not state.get("pending"):
        return
    ids = state["pending"]
    old = state["rules"]
    ensure(ids[:-1] == old, "pending")
    new = rules.compile_skill([tuple(k) for k in ids])
    path = crm.HOME / "skills" / skill.NAME / "SKILL.md"
    if os.path.lexists(path.parent):
        content = skill._snapshot(path)[0]
        if content == new:
            publisher(crm.HOME, new, new, permitted)
            state.update(previous=old, rules=ids, sha=rules.digest(new))
        else:
            ensure(old and content == rules.compile_skill([tuple(k) for k in old]), "conflict")
    else:
        ensure(not old, "missing")
    state.pop("pending")
    crm.save(STATE, state)


def diagnostic_window(plan, now):
    """Only a verified coverage or read exception can drive infrastructure tests."""
    ensure(plan["advisoryOnly"] is True and plan["actionsExecuted"] is False
           and 0 <= now - plan["at"] < crm.PERIOD, "stale")
    if plan["state"] == "ready" and plan["expiresAt"] > now:
        return False, plan["expiresAt"]
    reason = plan.get("diagnostic")
    ensure(reason in ("count_mismatch", "read_unavailable")
           and plan == dict(crm.hold(plan["at"]), diagnostic=reason), "unusable")
    return True, plan["at"] + crm.PERIOD


def cycle(client, router, clock=time.time, publisher=skill.publish):
    s = client.call("status")
    gate(s, clock())
    now = int(clock())
    state = load_state()
    ensure(now - state["last"] >= 600, "too_soon")
    plan = read_json(crm.STATE / "latest.json")
    technical, deadline = diagnostic_window(plan, now)
    ensure(plan["at"] > state["last"], "stale")

    def permitted():
        return gate(client.call("status"), clock()) and clock() < deadline

    if state.get("technicalOnly", False) != technical:
        # Never apply delayed examples across a change in permitted scope.
        state.update(question=None, receipt=None)
    state["technicalOnly"] = technical
    if not technical:
        reconcile(state, publisher, permitted)
    consume(client, router, state, clock)
    if technical:
        signals = sorted({"ROUTER"} | ({"MODEL"} & set(rules.observe(s, None, now))))
    else:
        signals = rules.observe(s, crm.summary(plan), now)
    # Exercise the actual routed code even when live work consists only of holds.
    task = TASKS[state["rounds"] % len(TASKS)]
    passed = True
    try:
        count = probe(task, router)
        state["cases"] = rehearse(state.get("cases", []), plan["plans"])
    except Exception:
        passed, count = False, 0
    old = [tuple(k) for k in state["rules"]]
    if technical:
        new, gain = old, 0
        tests = rules.verify(old, old, signals)[0] if passed else 0
    else:
        new, tests, gain = rules.learn(old, state["observed"], signals) if passed else (old, 0, 0)
    size = len(rules.select(new, signals))
    outcome = "idle"

    if new and passed and not technical:
        raw = rules.compile_skill(new)
        previous = rules.compile_skill(old) if old else None
        if gain:
            state["pending"] = [list(k) for k in new]
            crm.save(STATE, state)
        outcome = publisher(crm.HOME, raw, previous, permitted)
        state.pop("pending", None)
        if gain:
            state["previous"] = state["rules"]
        state["rules"] = [list(k) for k in new]
        state["sha"] = rules.digest(raw)
    ensure(permitted(), "stale")
    state["observed"] = (state["observed"] + [signals])[-96:]
    state["last"] = plan["at"]
    state["rounds"] += 1
    state["verifiedAt"] = state["last"] if passed else None
    q = state["question"]
    if not q or now - q["at"] >= TTL:
        q = dict(id=secrets.token_hex(12), at=int(clock()), revision=s["registryRevision"])
        state["question"] = q
    proof = crm.save(STATE, state)
    emit("CYCLE", at=now, technicalOnly=technical, signals=signals, before=size-gain, after=size, total=len(new),
         probeResult="PASS" if passed else "FAIL", regressionPairs=len(state.get("cases", [])),
         added=new[-1] if gain else [], tests=tests, probe=task, checks=count,
         skill=outcome, sha=state.get("sha"), receipt=proof, question=q["id"],
         expires=q["at"] + TTL, sent=0, paidCalls=0)
    return state


class Panel:
    def __init__(self, client):
        self.client = client

    def call(self, operation):
        ensure(operation in ("status", "snapshot"), "read_only")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return self.client.call(operation)


def joint(panel, state, history, clock=time.time):
    from msw_engine import growth_release as release, growth_proposal as proposal
    plan = read_json(crm.STATE / "latest.json")
    technical, deadline = diagnostic_window(plan, clock())
    ensure(plan["at"] == state["verifiedAt"], "joint_plan")

    def permitted():
        return gate(panel.call("status"), clock()) and clock() < deadline

    if technical:
        # Never route a held case. Restrict generation to the two infrastructure bits.
        mask = 256 | (512 if "MODEL" in state["observed"][-1] else 0)
    else:
        mask = proposal.observe(plan, state["observed"][-1])
    event, request = release.update(ROOT, crm.HOME, read_json, permitted, mask, history,
                                    state["question"], state["receipt"], technical=technical)
    print("MSW_GROWTH_V2 " + json.dumps(event, sort_keys=True), flush=True)
    if request:
        print("MSW_GROWTH_V2 " + json.dumps(dict(event="PROPOSAL", **request), sort_keys=True), flush=True)


def main():
    ensure(os.getenv("RENDER_SERVICE_ID") == crm.SERVICE and os.getenv("MSW_HERMES_POLICY_ENABLED") == "1"
           and os.getenv("MSW_GROWTH_DISABLED", "0") == "0", "service")
    os.umask(0o077)
    crm.safe_dir(crm.BASE)
    ROOT.mkdir(mode=0o700, exist_ok=True)
    crm.safe_dir(ROOT)
    ensure(not ROOT.stat().st_mode & 0o077 and not os.path.lexists(ROOT / "STOP"), "pause")
    from msw_engine.hermes_operator_native import read
    link = crm.BASE / "msw-ai-registry"
    crm.safe_dir(link)
    read(link / "hermes_panel_client.py")
    sys.path.append(str(link))
    os.environ["HERMES_HOME"] = str(crm.HOME)
    from hermes_constants import get_hermes_home
    ensure(Path(get_hermes_home()).resolve() == crm.HOME, "home")
    from hermes_panel_client import Client
    from msw_engine.router_pr63_entry.plugin import _route
    panel = Panel(Client())

    def route(q):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return _route(q, crm.HOME)

    new_install = not os.path.lexists(ROOT / "joint.json")
    state = cycle(panel, route)
    if state.get("verifiedAt"):
        joint(panel, state, True)
        if new_install and state["question"]:
            # Allow the initial reviewer to return examples before the next tick.
            time.sleep(100)
            consume(panel, route, state, time.time)
            if not state["question"]:
                joint(panel, state, False)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        code = str(exc) if type(exc) is ValueError and re.fullmatch("[a-zA-Z_]{1,28}", str(exc)) else type(exc).__name__
        emit("HOLD", reason=code)
        sys.exit(1)
