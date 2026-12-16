"""Read-only, exception-first Hermes operations triage for authenticated MSW aggregates.

This component neither reads personal case data nor sends messages, assigns jobs,
charges clients, approves settlements, or changes any operational state. Existing
CRM/dispatch/finance connectors remain the sole source of truth.
"""
from __future__ import annotations

from datetime import datetime, timezone

SCHEMA = "msw.hermes.operations.snapshot.v1"
PROVENANCE = "authenticated_msw_aggregate_connectors"


def _count(data: dict, key: str) -> int:
    value = data.get(key, 0)
    if type(value) is not int or value < 0 or value > 100_000_000_000:
        raise ValueError("invalid_aggregate_count")
    return value


def _section(sources: dict, name: str) -> dict:
    value = sources.get(name)
    if not isinstance(value, dict):
        raise ValueError("missing_aggregate_source:" + name)
    return value


def _time(value: str) -> datetime:
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError("invalid_observation_time")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("invalid_observation_time") from exc
    if parsed.tzinfo is None:
        raise ValueError("observation_timezone_required")
    return parsed.astimezone(timezone.utc)


def analyze(snapshot: dict, *, now: datetime | None = None) -> dict:
    """Classify only verifiable aggregate exceptions, not customer conversations.

    Callers must supply fresh aggregate snapshots retrieved through authenticated
    connectors. A source outage fails closed, not as a fabricated all-clear.
    """
    if not isinstance(snapshot, dict) or set(snapshot) != {"schema", "provenance", "observed_at", "sources"}:
        raise ValueError("operations_snapshot_schema")
    if snapshot["schema"] != SCHEMA or snapshot["provenance"] != PROVENANCE:
        raise ValueError("operations_snapshot_provenance")
    observed = _time(snapshot["observed_at"])
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    age = (current - observed).total_seconds()
    if age < -60:
        raise ValueError("operations_snapshot_future")
    sources = snapshot["sources"]
    if not isinstance(sources, dict) or set(sources) != {"operations", "service_health", "sms", "billing", "settlements"}:
        raise ValueError("operations_snapshot_sources")
    operations = _section(sources, "operations")
    service = _section(sources, "service_health")
    sms = _section(sources, "sms")
    billing = _section(sources, "billing")
    settlements = _section(sources, "settlements")
    if not all(isinstance(operations.get(x), dict) for x in ("totals", "health")):
        raise ValueError("operations_aggregate_missing")
    if not isinstance(service.get("channels"), list) or len(service["channels"]) > 12:
        raise ValueError("operations_channels_invalid")
    if type(sms.get("ready")) is not bool or type(billing.get("ready")) is not bool:
        raise ValueError("operations_readiness_invalid")
    if type(settlements.get("ownerApprovalRequired")) is not bool or type(settlements.get("transfers")) is not bool:
        raise ValueError("operations_finance_flags_invalid")

    owner, autonomous, blocked = [], [], []

    def item(target: list, code: str, *, level: str, count: int, next_action: str) -> None:
        target.append({"code": code, "severity": level, "count": count,
                       "next_action": next_action, "verified_action": False})

    if age > 1800:
        item(blocked, "stale_source_snapshot", level="high", count=1,
             next_action="Refresh authenticated aggregate sources before any decision")
        return _result(owner, autonomous, blocked, snapshot, observed, age, status="hold_source_stale")

    totals, health = operations["totals"], operations["health"]
    unavailable = _count(totals, "withoutAvailable")
    urgent, overdue = _count(totals, "urgent"), _count(totals, "overdue")
    uncertain = _count(health, "uncertain")
    if unavailable:
        item(autonomous, "contractor_match_gap", level="high" if urgent or overdue else "normal",
             count=unavailable, next_action="Verify service/location and candidate availability in source CRM; do not promise a slot")
    if urgent or overdue:
        item(owner, "urgent_or_overdue_cases", level="high", count=urgent + overdue,
             next_action="Review time-sensitive case blockers; leave existing case ownership unchanged")
    if uncertain:
        item(blocked, "uncertain_delivery", level="high", count=uncertain,
             next_action="Reconcile original provider sent state; never resend an uncertain message")

    seen = set()
    for channel in service["channels"]:
        if not isinstance(channel, dict) or channel.get("channel") not in {"email", "olx", "sms"}:
            raise ValueError("operations_channel_invalid")
        name = channel["channel"]
        if name in seen:
            raise ValueError("operations_channel_duplicate")
        seen.add(name)
        issues = _count(channel, "uncertain") + _count(channel, "stuck")
        if issues and not (name == "email" and uncertain >= issues):
            item(blocked, "channel_" + name + "_unverified", level="high", count=issues,
                 next_action="Reconcile delivery receipts from originating provider; do not retry an uncertain send")

    if not sms["ready"] and (_count(sms, "waiting") or sms.get("cases") is True):
        item(autonomous, "sms_device_not_ready", level="normal", count=max(1, _count(sms, "waiting")),
             next_action="Check paired device heartbeat and STOP handling; do not send SMS until gateway is ready")

    pending_billing = _count(billing, "requests")
    if not billing["ready"] and pending_billing:
        item(owner, "payment_provider_configuration", level="high", count=pending_billing,
             next_action="Review merchant account configuration; do not generate or send payment links")

    due = _count(settlements, "contractorDueCents")
    owner_due = _count(settlements, "mswDueCents")
    held = _count(settlements, "held")
    if due or owner_due or held:
        item(owner, "financial_settlement_approval", level="high", count=max(1, held),
             next_action="Verify completed work, acceptance, payment receipts and agreed split; owner approval before any transfer")
    if settlements["transfers"] is True:
        item(blocked, "unexpected_autonomous_transfers", level="critical", count=1,
             next_action="Suspend automated transfers and verify payment controls")

    return _result(owner, autonomous, blocked, snapshot, observed, age, status="reviewed")


def _result(owner: list, autonomous: list, blocked: list, snapshot: dict, observed: datetime, age: float, *, status: str) -> dict:
    return {"schema": "msw.hermes.operations.triage.v1", "source_schema": snapshot["schema"],
            "observed_at": observed.isoformat(), "snapshot_age_seconds": max(0, int(age)),
            "status": status, "owner_attention": owner, "hermes_work": autonomous,
            "holds": blocked, "owner_attention_count": len(owner),
            "financial_transfers_executed": False, "messages_sent": False,
            "assignments_created": False, "side_effects": [],
            "basis": "Authenticated aggregates supplied by the caller; not evidence of action execution"}
