"""Private, read-only Hermes operator entrypoint for the pinned MSW service.

No new listener, schedule, task claimant, payment transport or model calls.
The existing panel client authenticates all reads. Only counters leave this code.
"""
from __future__ import annotations

import contextlib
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

BASE = Path("/var/data/msw-hermes")
HOME = BASE / "home"
BIN = BASE / "envs/v0.23.0-2bd378ed1b8d/bin"
SERVICE = "srv-dbltdb9srm7s73ec0v00"
NAME = "msw-contractor-operator"
ENTRY = Path(__file__).resolve()
ROOT = ENTRY.parents[1]
SKILL = ROOT / "skills" / NAME / "SKILL.md"
PANELS = ("radar", "crm", "settle")
READS = (("crm", "overview"), ("crm", "assignments"),
         ("settle", "settlements"), ("radar", "overview"))


class Hold(Exception):
    pass


def require(condition, reason):
    if not condition:
        raise Hold(reason)


def number(row, field):
    value = row.get(field)
    require(type(value) is int and 0 <= value <= 100_000_000_000, "counter_" + field)
    return value


def fresh(ms, now):
    require(type(ms) is int and -60 <= now - ms / 1000 <= 1800, "source_age")


def panel_ready(client, now):
    status = client.call("status")
    require(status.get("agentId") == "hermes-render-central" and status.get("paused") is False,
            "registry_paused_or_identity")
    access = status.get("portalAccess")
    if not isinstance(access, dict):
        access = client.call("portals.run", {"op": "status"})
    require(access.get("ok") is True and access.get("paused") is False, "portals_paused")
    for name in PANELS:
        rows = [r for r in access["portals"] if r.get("portal") == name]
        require(len(rows) == 1 and rows[0].get("configured") is True
                and rows[0].get("paused") is False and name not in access["stopped"], name + "_paused")
        last = next((e for e in rows[0]["events"] if e.get("op") == "auto"
                     and e.get("origin") == "heartbeat" and e.get("status") != "running"), None)
        require(last and last.get("status") == "ok", name + "_heartbeat")
        fresh(last.get("finished"), now)


def read_summary(client, clock=time.time):
    panel_ready(client, clock())
    data = {}
    for portal, op in READS:
        reply = client.call("portals.run", {"op": op, "portal": portal, "args": {}})
        require(reply.get("ok") is True and reply.get("scope") ==
                "msw:hermes:operations:v1:" + portal, "scope_" + op)
        data[(portal, op)] = reply
    counts = data["crm", "overview"]["counts"]
    matching = data["crm", "assignments"]
    require(matching.get("sent") is False, "unexpected_contact")
    cover = matching["coverage"]
    ledger = data["settle", "settlements"]
    jobs = ledger["crmJobs"]
    require(ledger.get("currency") == "PLN" and ledger.get("unit") == "grosz"
            and ledger.get("ownerApprovalRequired") is True and ledger.get("transfers") is False
            and jobs.get("transfers") is False and jobs.get("status") == "synced", "settlement_gate")
    fresh(jobs.get("checkedMs"), clock())
    panel_ready(client, clock())
    result = {"scope": "read_only", "contractors": number(counts, "contractors"),
              "unassigned": number(counts, "unassignedForms"), "need_details": number(counts, "needDetails"),
              "total": number(cover, "total"), "scanned": number(cover, "scanned"),
              "no_match": number(cover, "withoutAvailable"), "jobs": number(jobs, "total"),
              "open_jobs": number(jobs, "open"), "held": number(jobs, "held"),
              "factory_queue": number(data["radar", "overview"]["counts"], "queued"),
              "owner_review": any(number(jobs, key) > 0 for key in
                                  ("contractorDueCents", "mswDueCents", "held")),
              "transfers": False, "actions_executed": False}
    require(result["no_match"] <= result["scanned"] <= result["total"]
            and result["open_jobs"] <= result["jobs"], "counts_conflict")
    result["coverage_complete"] = result["scanned"] == result["total"] == result["unassigned"]
    return result


def safe_dir(path):
    s = path.lstat()
    require(path.resolve() == path and stat.S_ISDIR(s.st_mode)
            and s.st_uid == os.geteuid() and not s.st_mode & 0o022, "directory")


def read(path):
    require(path.resolve() == path, "path")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
        s = os.fstat(stream.fileno())
        require(stat.S_ISREG(s.st_mode) and s.st_uid == os.geteuid() and s.st_nlink == 1
                and not s.st_mode & 0o022 and s.st_size <= 2_000_000, "file")
        raw = stream.read(2_000_001)
        require(len(raw) == s.st_size, "file_changed")
        return raw


def live():
    link = BASE / "msw-ai-registry"
    safe_dir(link)
    read(link / "hermes_panel_client.py")
    sys.path.insert(0, str(link))
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        from hermes_panel_client import Client
        return read_summary(Client())


CATALOG = """from tools.skills_tool import _skill_catalog, skill_view
import sys,json
from pathlib import Path
# In Hermes 0.23 skip_disabled=True bypasses the disabled-name filter.
name, mode = sys.argv[1:]
inventory = mode == 'all'
rows = _skill_catalog(skip_disabled=inventory, include_hidden=inventory)
found = [[r['name'],r['load_name'],str(r['path'])] for r in rows if r['name'].lower()==name]
if not inventory and len(found) == 1:
    view = json.loads(skill_view(name, preprocess=False))
    text = Path(found[0][2]).read_text(encoding="utf-8")
    if (view.get('success') is not True or view.get('name') != name
            or view.get('content') != text):
        raise SystemExit(4)
print('MSW_OP_ROWS '+json.dumps(found))
"""


def catalog(home, mode):
    env = {"HOME": str(home), "HERMES_HOME": str(home), "LANG": "C.UTF-8",
           "HERMES_ENABLE_PROJECT_PLUGINS": "0", "PYTHONDONTWRITEBYTECODE": "1",
           "PATH": str(BIN) + ":/usr/local/bin:/usr/bin:/bin", "NO_COLOR": "1"}
    p = subprocess.run([str(BIN / "python"), "-I", "-B", "-c", CATALOG, NAME, mode],
                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                       env=env, cwd=BASE, timeout=40)
    require(p.returncode == 0 and b"MSW_OP_ROWS " in p.stdout, "native_catalog")
    return json.loads(p.stdout.rsplit(b"MSW_OP_ROWS ", 1)[1].splitlines()[0])


def publish(home, raw):
    root = home / "skills"
    safe_dir(root)
    target = root / NAME
    path = target / "SKILL.md"
    created = False
    if not os.path.lexists(target):
        require(not catalog(home, "all"), "catalog_conflict")
        target.mkdir(mode=0o700)
        created = True
        try:
            with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_WRONLY, 0o600), "wb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
        except Exception:
            # Do not delete anything of unknown provenance.
            if not os.path.lexists(path):
                target.rmdir()
            raise
    safe_dir(target)
    require(read(path) == raw, "existing_skill_conflict")
    try:
        require(catalog(home, "enabled") == [[NAME, NAME, str(path)]], "native_not_visible")
    except Exception:
        if created and read(path) == raw:
            path.unlink()
            target.rmdir()
        raise
    return created


def verify_cli():
    """Exercise the exact command documented in the native procedure, without writes."""
    from msw_engine.hermes_business_policy import POLICY_REVISION
    base = dict(source_event_id="synthetic-event", crm_revision="synthetic-rev",
                snapshot_fresh=True, case_id="synthetic-case")
    assignment = dict(base, price_grosze=150000, parts_grosze=30000,
                      **{k: True for k in ("lead_verified", "contractor_qualified",
                         "service_verified", "locality_verified", "quote_version_verified",
                         "customer_quote_accepted", "contractor_quote_accepted",
                         "terms_match_exactly", "payment_method_agreed",
                         "no_open_job_for_contractor", "no_outstanding_balance",
                         "crm_assignment_gate_allowed")})
    settlement = dict(base, price_grosze=150000, parts_grosze=30000,
                      job_code="synthetic-job", job_verified=True, no_dispute=True,
                      customer_acceptance_confirmed=True, financial_terms_signed=True,
                      crm_settlement_gate_allowed=True, payment_route="through_msw",
                      payment_confirmed_by_provider=True, provider_status="BOOKED",
                      currency="PLN", terms_mode="percentage", worker_share_pct=70)
    ready = "READY_FOR_EXISTING_CRM_GATE"
    cases = (
        ("job_assignment", assignment, ready),
        ("job_assignment", dict(assignment, customer_quote_accepted=False), "NEEDS_PROOF_OR_APPROVAL"),
        ("first_email", dict(base, individual_consent_verified=False), "NEEDS_PROOF_OR_APPROVAL"),
        ("reply_email", dict(base, stopped=True), "STOP"),
        ("reply_email", dict(base, uncertain_delivery=True), "RECONCILE_DONT_RESEND"),
        ("settlement_calculation", dict(settlement, provider_status="PENDING"), "PAYMENT_NOT_BOOKED"),
        ("settlement_calculation", dict(settlement, currency="EUR"), "CONFLICTING_EVIDENCE"),
        ("settlement_calculation", settlement, ready),
        ("payout", dict(base, owner_approved=True), "PAYMENT_TRANSFER_REQUIRES_SEPARATE_AUTHORIZATION"),
    )
    for index, (action, facts, expected) in enumerate(cases):
        p = subprocess.run([sys.executable, "-I", "-B", str(ENTRY), "--review"],
                           input=json.dumps({"action": action, "facts": facts}).encode(),
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=4)
        prefix = b"MSW_OPERATOR result "
        require(p.returncode == 0 and p.stdout.startswith(prefix), "review_command")
        out = json.loads(p.stdout[len(prefix):])
        require(out.get("code") == expected and out.get("external_action_performed") is False
                and out.get("policy_revision") == POLICY_REVISION
                and out.get("permitted") is (expected == ready), "review_case_" + str(index))
        if action == "settlement_calculation" and out["permitted"]:
            result = out["calculations"]
            require((result["worker_profit_grosze"], result["msw_profit_grosze"],
                     result["transfer_executed"]) == (84000, 36000, "NO"), "split")
    return {"passed": len(cases), "revision": POLICY_REVISION, "external_actions": False}


def install():
    from msw_engine.hermes_policy_probe import run
    receipt = run()
    require(receipt.get("state") == "ready_local_only" and receipt.get("synthetic_checks_passed") == 4
            and receipt.get("skill_file_present") is True, "policy_probe")
    print("MSW_OPERATOR hermes_policy_probe_readback", json.dumps(receipt), flush=True)
    require(re.fullmatch(r"/[A-Za-z0-9_./-]+", str(ENTRY)), "entry")
    print("MSW_OPERATOR review_readback", json.dumps(verify_cli()), flush=True)
    source = SKILL.read_bytes()
    require(hashlib.sha256(source).hexdigest() == "eca755821b2810a60915bf4a6199f01bd8c6f2d1dd6d4918633c68ad8e9cdc1b", "skill_sha256")
    raw = source.replace(b"{{MSW_OPERATOR_ENTRY}}", str(ENTRY).encode())
    require(str(ENTRY).encode() in raw, "entry_missing")
    for p in (BASE, HOME, HOME / "skills", BIN):
        safe_dir(p)
    before = read(HOME / "config.yaml")
    with tempfile.TemporaryDirectory(dir=BASE, prefix="operator-trial-") as trial:
        (Path(trial) / "skills").mkdir(mode=0o700)
        publish(Path(trial), raw)
    require(before == read(HOME / "config.yaml"), "config_changed")
    created = publish(HOME, raw)
    require(before == read(HOME / "config.yaml"), "config_changed")
    print("MSW_OPERATOR native_readback", json.dumps({"created": created, "visible": True, "skill_view": True,
          "config_unchanged": True, "sha256": hashlib.sha256(raw).hexdigest()}), flush=True)


def unique_fields(pairs):
    result = dict(pairs)
    require(len(pairs) == len(result), "duplicate_field")
    return result


def evaluate(stream):
    from msw_engine.tasks import hermes_business_guard
    from msw_engine.hermes_business_policy import ALLOWED_ACTIONS
    raw = stream.read(16385)
    require(len(raw) <= 16384, "payload_limit")
    data = json.loads(raw, object_pairs_hook=unique_fields)
    require(isinstance(data, dict) and isinstance(data.get("action"), str)
            and data["action"] in ALLOWED_ACTIONS, "action")
    return hermes_business_guard(data, Path("."))


def main(argv):
    require(os.getenv("RENDER_SERVICE_ID") == SERVICE and os.getenv("MSW_HERMES_POLICY_ENABLED") == "1",
            "service_or_flag")
    os.umask(0o077)
    sys.path.insert(0, str(ROOT))
    if argv == ["--review"]:
        return evaluate(sys.stdin.buffer)
    if argv == ["--install"]:
        install()
    else:
        require(argv == ["--status"], "arguments")
    return live()


if __name__ == "__main__":
    try:
        print("MSW_OPERATOR result", json.dumps(main(sys.argv[1:]), sort_keys=True), flush=True)
    except Exception as exc:
        reason = str(exc) if isinstance(exc, Hold) else type(exc).__name__
        print("MSW_OPERATOR HOLD", reason, flush=True)
        sys.exit(1)
