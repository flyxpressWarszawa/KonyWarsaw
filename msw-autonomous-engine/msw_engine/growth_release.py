"""Private, reversible releases of a generated diagnostic function and its tests.

Only bounded predicates over aggregate flags. All executable bytes are derived
locally from a fixed grammar. A stored program must match that grammar exactly.
"""
import json
import os
import re
import time
from itertools import combinations

from msw_engine import crm_router_native as crm
from msw_engine import growth_compiler as compiler
from msw_engine import growth_proposal as proposal
from msw_engine import growth_skill as skill
from msw_engine.growth_rules import ensure, digest

NAME = "msw-diagnoza-kolejki"
HEADER = """---
name: msw-diagnoza-kolejki
description: Porównaj przyczyny oczekiwania w kolejce z ostatnią diagnozą Hermesa. Wyłącznie kontrole wewnętrzne.
---

"""
EXAMPLE = re.compile(r"RULE2 ([a-f0-9]{24}) (NEW|[0-9]{1,2}) ([0-9]{1,4}) ([0-9]{1,4})")


def example(text, token):
    m = EXAMPLE.fullmatch(text)
    if not m or m[1] != token:
        return None
    target = -1 if m[2] == "NEW" else int(m[2])
    hit, miss = int(m[3]), int(m[4])
    if max(hit, miss) > 1023 or hit == miss or target >= compiler.MAX_RULES:
        return None
    return [target, hit, miss]


def matches(rule, mask):
    return mask & (rule[0] | rule[1]) == rule[0]


def fit(seed, tests):
    """Synthesize the nearest consistent condition with at most three literals."""
    compiler.validate([seed])
    yes, no = tests
    ensure(yes and no and not set(yes).intersection(no), "conflict")
    ensure(all(type(v) is int and 0 <= v < 1024 for v in yes+no), "mask")
    focus = 1 << seed[2]
    ensure(all(v & focus for v in yes), "focus")
    options = []
    for width in range(3):
        for extra in combinations([1 << n for n in range(10) if n != seed[2]], width):
            used = focus | sum(extra)
            need = used & yes[0]
            row = [need, used ^ need, seed[2]]
            if all(matches(row, v) for v in yes) and not any(matches(row, v) for v in no):
                distance = (need ^ seed[0]).bit_count() + (row[1] ^ seed[1]).bit_count()
                options.append((distance, width, row[1].bit_count(), row))
    ensure(options, "no_solution")
    return min(options)[-1]


def suite_digest(tests):
    return digest(json.dumps(tests, separators=(",", ":")).encode("ascii"))


def verify(book):
    clauses, tests = book["clauses"], book["tests"]
    compiler.validate(clauses)
    ensure(len(tests) == len(clauses), "missing_tests")
    if "suite" in book:
        ensure(book["suite"] == suite_digest(tests), "regression")
    source = compiler.compile_source(clauses)
    ensure(book["code"] == source.decode("ascii") and book["sha"] == digest(source), "program_drift")
    raw, matrix = compiler.verify(clauses, installed=book["code"].encode("ascii"))
    ensure(source == raw, "compiler_drift")
    for idx, (yes, no) in enumerate(tests):
        ensure(yes and no and max(len(yes), len(no)) <= 32, "test_bounds")
        for bit, expected in [(x, True) for x in yes] + [(x, False) for x in no]:
            ensure(type(bit) is int and 0 <= bit < 1024 and (idx in matrix[bit]) == expected, "regression")
    return matrix


def pack(clauses, tests):
    source = compiler.compile_source(clauses)
    return dict(clauses=clauses, tests=tests, code=source.decode("ascii"), sha=digest(source),
                suite=suite_digest(tests))


def build(old, request, sample):
    """Reproduce a counterexample, fix one rule, retain all earlier examples."""
    target, hit, miss = sample
    ensure(type(target) is int and -1 <= target < len(old["clauses"]), "target")
    ensure(all(type(v) is int and 0 <= v < 1024 for v in (hit, miss)) and hit != miss, "mask")
    ensure(request["base"] == old["sha"], "stale_base")
    prior = verify(old)
    clauses = list(old["clauses"])
    tests = list(old["tests"])
    adding = target == -1
    if adding:
        target = len(clauses)
        seed = request["seed"]
        ensure(seed is not None and matches(seed, request["mask"]), "unsupported")
        compiler.validate(clauses + [seed])
        ensure(matches(seed, hit), "example_context")
        # Hermes supplies the positive observation and its focus-removed counterexample.
        cases = [[request["mask"]], [request["mask"] & ~(1 << seed[2])]]
        clauses.append(seed)
        tests.append(cases)
    else:
        seed, cases = clauses[target], tests[target]
        ensure(matches(seed, request["mask"]), "unobserved")
    ensure(hit & (1 << seed[2]), "example_focus")
    tests[target] = [sorted(set(values + [v])) for values, v in zip(cases, (hit, miss))]
    if not adding and matches(seed, hit) and not matches(seed, miss):
        # A second opinion can add coverage without forcing a fake code change.
        pair = dict(index=target, rule=seed, hit=hit, miss=miss)
        ensure(request.get("boundary") == pair and request["seed"] is None
               and not request.get("technicalOnly")
               and proposal.boundary(request["mask"], clauses, old["tests"]) == pair, "no_defect")
        extra = sum(map(len, tests[target])) - sum(map(len, cases))
        ensure(extra > 0, "duplicate_tests")
        new = pack(clauses, tests)
        ensure(new["sha"] == old["sha"] and verify(new) == prior, "regression")
        return new, dict(index=target, addedTests=extra, repaired=False, failures=0, passed=2)
    # Execute the draft first. A repair is counted only if its tests really fail.
    _, draft = compiler.verify(clauses)
    failures = int(target not in draft[hit]) + int(target in draft[miss])
    fixed = fit(seed, tests[target])
    if (adding and fixed != seed) or fixed[0] != seed[0]:
        ensure(proposal.supported_refinement(seed, fixed), "example_context")
    ensure((fixed != seed) == bool(failures), "repair_proof")
    clauses[target] = fixed
    new = pack(clauses, tests)
    ensure(new["sha"] != old["sha"], "no_change")
    candidate = verify(new)
    for before, after in zip(prior, candidate):
        ensure([x for x in before if x != target] == [x for x in after if x != target], "regression")
    # Require observable value on the event that prompted the proposal.
    ensure(target in candidate[request["mask"]], "lost_observation")
    return new, dict(index=target, before=seed, after=fixed, repaired=seed != fixed,
                     failures=failures, passed=2)


def document(book, mask, *, neutral=False):
    if not book["clauses"]:
        if neutral:
            return (HEADER + "Brak aktywnych reguł. Zachowaj wszystkie blokady.\n").encode()
        return None
    active = verify(book)[mask]
    return (HEADER + proposal.render(book["clauses"], active)).encode()


def _same_live(home, expected):
    path = home / "skills" / NAME / "SKILL.md"
    if expected is None:
        return not os.path.lexists(path.parent)
    return os.path.lexists(path) and skill._snapshot(path)[0] == expected


def prior_text(s):
    # Recreate previous presentation without running a potentially damaged program.
    book = s["current"]
    if not book["clauses"]:
        return document(book, s["mask"], neutral=s.get("neutral", False))
    compiler.validate(book["clauses"])
    ids = [i for i, row in enumerate(book["clauses"]) if matches(row, s["mask"])]
    return (HEADER + proposal.render(book["clauses"], ids)).encode()


def offer_boundary(ticket, book, technical):
    """Also support an outstanding empty proposal from an older worker."""
    if (ticket and ticket["seed"] is None and not technical and not ticket.get("technicalOnly")
            and ticket["base"] == book["sha"] and "boundary" not in ticket):
        ticket["boundary"] = proposal.boundary(ticket["mask"], book["clauses"], book["tests"])


def update(root, home, read, permitted, mask, history, question, receipt, publish=skill.publish, *, technical=False):
    """The CRM worker lock serializes this journal. The live pointer is one atomic file."""
    path = root / "joint.json"
    initial = pack([], [])
    s = read(path) if os.path.lexists(path) else dict(current=initial, prior=None, mask=0, request=None,
                                                     history=[], processed=None, version=1)
    ensure(s["version"] == 1 and type(mask) is int and 0 <= mask < 1024, "version")
    ensure(not technical or mask in (256, 768), "technical_scope")
    event = {"event":"CURRENT", "technicalOnly":technical}
    def native(book, m):
        return document(book, m, neutral=s.get("neutral", False))

    ensure(permitted(), "pause")
    # Reconcile a completed swap, or rebuild the reviewed candidate once more
    # if the process died before the swap. Never overwrite an unexpected file.
    if s.get("pending"):
        pending = s["pending"]
        verify(pending["book"])
        desired = native(pending["book"], pending["mask"])
        evidence = pending.get("evidence")
        # A tests-only change can have exactly the same presentation. Its
        # presence on disk is no proof that the new suite was committed.
        installed = (desired is not None and (not evidence or desired != prior_text(s))
                     and _same_live(home, desired))
        resume = False
        if not installed:
            ensure(_same_live(home, prior_text(s)), "conflict")
            if evidence:
                req = evidence["request"]
                resume = (req["id"] == s["processed"] and req.get("technicalOnly", False) == technical
                          and pending["mask"] == mask == req["mask"]
                          and 0 <= time.time() - evidence["at"] < 1800)
                if resume:
                    rebuilt, _ = build(s["current"], req, evidence["example"])
                    ensure(rebuilt == pending["book"], "regression")
                else:
                    event.update(event="REJECTED", reason="stale_recovery")
        if installed or resume:
            publish(home, desired, desired if installed else prior_text(s), permitted, name=NAME)
            ensure(_same_live(home, desired) and permitted(), "native_readback")
            if pending.get("rollback"):
                s["prior"] = None
            elif pending["book"]["sha"] != s["current"]["sha"]:
                s["prior"] = s["current"]
            s.update(current=pending["book"], mask=pending["mask"])
            event["event"] = "RECOVERED"
        if evidence:
            event.update(id=evidence["request"]["id"], revision=evidence["revision"])
        ensure(permitted(), "pause")
        s.pop("pending")
        crm.save(path, s)
    old = s["current"]
    try:
        verify(old)
    except ValueError as exc:
        if str(exc) not in {"program_drift", "compiler_drift", "regression", "missing_tests", "test_bounds"}:
            raise
        # Never execute changed bytes. Recover a verified older program only.
        if not s.get("prior"):
            raise
        verify(s["prior"])
        event["event"] = "ROLLBACK"
    new = s["prior"] if event["event"] == "ROLLBACK" else old
    req = s.get("request")
    offer_boundary(req, new, technical)
    if req and receipt and req["id"] == receipt["id"] and s.get("processed") != req["id"]:
        s.update(processed=req["id"], request=None)
        event.update(id=req["id"], revision=receipt["revision"])
        if new is old and receipt["result"] == "PASS" and receipt.get("example"):
            try:
                ensure(req.get("technicalOnly", False) == technical, "changed_scope")
                if technical:
                    idx, hit, miss = receipt["example"]
                    ensure(idx == -1 and not (hit | miss | req["mask"]) & ~768, "technical_scope")
                new, details = build(old, req, receipt["example"])
                if technical and any(n & ~768 for n in details["after"][:2]):
                    new = old
                    raise ValueError("technical_scope")
                event.update(event="TESTS" if "addedTests" in details else "RELEASE", **details)
            except ValueError as exc:
                event.update(event="REJECTED", reason=str(exc) if re.fullmatch("[a-z_]{1,32}", str(exc)) else "validation")
    # When falling back to the empty baseline publish a neutral notice instead
    # of leaving stale advice available. A healthy release later replaces it.
    previous = prior_text(s)
    if event["event"] == "ROLLBACK" and not new["clauses"]:
        s["neutral"] = True
    desired = native(new, mask)
    if desired is not None:
        if new != old or desired != previous:
            s["pending"] = dict(book=new, mask=mask, rollback=event["event"] == "ROLLBACK")
            if event["event"] in ("RELEASE", "TESTS"):
                s["pending"]["evidence"] = dict(request=req, example=receipt["example"],
                                                revision=receipt["revision"], at=int(time.time()))
            ensure(permitted(), "pause")
            crm.save(path, s)
        event["skill"] = publish(home, desired, previous, permitted, name=NAME)
        s.pop("pending", None)
    if event["event"] == "ROLLBACK" or new["sha"] != old["sha"]:
        s["prior"] = old if event["event"] != "ROLLBACK" else None
    s.update(current=new, mask=mask)
    if history:
        s["history"] = (s["history"] + [mask])[-96:]
    if question and (not s.get("request") or s["request"]["id"] != question["id"]):
        seed = proposal.propose(mask, s["history"][:-1], new["clauses"])
        s["request"] = dict(id=question["id"], mask=mask, seed=seed, base=new["sha"], technicalOnly=technical)
        offer_boundary(s["request"], new, technical)
    ensure(permitted(), "pause")
    proof = crm.save(path, s)
    saved = read(path)
    ensure(saved == s, "readback")
    live = saved["current"]
    matrix = verify(live)
    ensure(_same_live(home, desired), "native_readback")
    event.update(sha=live["sha"], suite=suite_digest(live["tests"]), readback=proof,
                 rules=len(live["clauses"]), checks=len(matrix),
                 examples=sum(len(xs) for pair in live["tests"] for xs in pair),
                 active=matrix[mask], paidCalls=0, sent=0)
    return event, s.get("request")
