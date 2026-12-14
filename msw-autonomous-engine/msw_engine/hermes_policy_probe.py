"""Read-only runtime smoke probe for the Hermes contractor policy.

No CRM, Gmail, payment processor, remote API, or private input is accessed.
All checks use synthetic metadata to establish local policy capability.
"""

import os
from pathlib import Path
from .hermes_business_policy import SCHEMA, review


def run():
    if os.getenv("MSW_HERMES_POLICY_ENABLED") != "1":
        return {"schema": "msw.hermes.policy-startup.v1",
                "enabled": False, "state": "disabled"}
    from .tasks import handlers, hermes_business_guard
    if "hermes.policy.review" not in handlers():
        raise RuntimeError("policy_capability_not_registered")
    base = {"source_event_id": "synthetic-smoke-event",
            "crm_revision": "synthetic-rev", "snapshot_fresh": True,
            "case_id": "synthetic-smoke-case"}
    spam = hermes_business_guard({
        "action": "first_email",
        "facts": {**base, "outbox_id": "synthetic-outbox",
                  "individual_consent_verified": False}}, Path("."))
    if spam["permitted"] or spam["external_action_performed"] is not False:
        raise RuntimeError("consent_guard_failed")
    accepted = {**base, "price_grosze": 150000, "parts_grosze": 30000,
                **{v: True for v in (
                    "lead_verified", "contractor_qualified", "service_verified",
                    "locality_verified", "quote_version_verified",
                    "contractor_quote_accepted", "customer_quote_accepted",
                    "terms_match_exactly", "payment_method_agreed",
                    "no_open_job_for_contractor", "no_outstanding_balance",
                    "crm_assignment_gate_allowed")}}
    assigned = hermes_business_guard({
        "action": "job_assignment", "facts": accepted}, Path("."))
    if not assigned["permitted"] or assigned["external_action_performed"] is not False:
        raise RuntimeError("dual_acceptance_positive_case_failed")
    accepted["customer_quote_accepted"] = False
    refused = hermes_business_guard({
        "action": "job_assignment", "facts": accepted}, Path("."))
    if refused["permitted"] or refused["external_action_performed"] is not False:
        raise RuntimeError("dual_acceptance_negative_case_failed")
    payout = review("payout", base).as_dict()
    if payout["permitted"] or payout["external_action_performed"] is not False:
        raise RuntimeError("payout_guard_failed")
    skill = Path(__file__).resolve().parents[1] / "skills" / "msw-contractor-operator" / "SKILL.md"
    return {
        "schema": "msw.hermes.policy-startup.v1",
        "enabled": True, "state": "ready_local_only",
        "policy_schema": SCHEMA, "capability_registered": True,
        "synthetic_checks_passed": 4,
        "skill_file_present": skill.is_file(),
        "crm_connected_proven": False,
        "outbound_action_performed": False,
        "payments_performed": False,
    }
