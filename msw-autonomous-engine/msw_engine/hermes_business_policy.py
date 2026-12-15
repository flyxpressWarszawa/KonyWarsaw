"""MSW Hermes: deterministic authorization guard for contractor operations.

This module cannot contact a CRM, send e-mail, book work or move money.  It
verifies provenance-labelled facts returned by the existing, authorized CRM.
The CRM and its existing mail/payment queues remain the only source of truth.
All payloads passed here contain *only codes/booleans/counts*, never PII.

Integration rule: run this immediately BEFORE a queue operation, and repeat
its evaluation with a fresh CRM snapshot immediately before the final commit.
If the CRM gate disagrees with this guard, the most restrictive rule wins.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
import json
from typing import Any, Mapping


SCHEMA = 'msw.hermes.business-policy.v1'
POLICY_REVISION = '2026-12-15.1'

# These are workflow validations; they never override CRM's live policies.
ALLOWED_ACTIONS = frozenset({
    'first_email', 'reply_email', 'job_offer', 'job_assignment',
    'job_completion', 'reconcile_payment', 'settlement_calculation',
    'payout',
})


@dataclass(frozen=True)
class Decision:
    action: str
    permitted: bool
    code: str
    requirements: tuple[str, ...] = ()
    receipt_key: str = ''
    calculations: Mapping[str, int | str] | None = None

    def as_dict(self) -> dict:
        return {
            'schema': SCHEMA, 'policy_revision': POLICY_REVISION,
            'action': self.action, 'permitted': self.permitted,
            'code': self.code, 'requirements': list(self.requirements),
            'receipt_key': self.receipt_key,
            'calculations': dict(self.calculations or {}),
            'external_action_performed': False,
        }


def _flag(facts: Mapping[str, Any], key: str) -> bool:
    # Only the actual JSON boolean true counts as a verified fact.
    return facts.get(key) is True


def _str(facts: Mapping[str, Any], key: str) -> bool:
    value = facts.get(key)
    return isinstance(value, str) and 1 <= len(value.strip()) <= 200


def _money(facts: Mapping[str, Any], key: str, *, positive=False) -> bool:
    v = facts.get(key)
    return type(v) is int and (v > 0 if positive else v >= 0) and v < 100_000_000_000


def _evidence(facts: Mapping[str, Any]) -> bool:
    return _str(facts, 'source_event_id') and _str(facts, 'crm_revision')


def _receipt_key(action: str, facts: Mapping[str, Any]) -> str:
    # Only irreversible-action identifiers; no message bodies, names or emails.
    keys = ('source_event_id', 'crm_revision', 'case_id', 'contact_id',
            'outbox_id', 'thread_id', 'quote_id', 'job_code', 'transaction_id')
    packet = {key: facts[key] for key in keys if _str(facts, key)}
    canonical = json.dumps([SCHEMA, action, packet], sort_keys=True, separators=(',', ':'))
    return sha256(canonical.encode('utf-8')).hexdigest()


def _deny(action: str, code: str, missing: list[str], facts: Mapping[str, Any]) -> Decision:
    return Decision(action, False, code, tuple(missing), _receipt_key(action, facts))


def _ok(action: str, facts: Mapping[str, Any], calculations=None) -> Decision:
    return Decision(action, True, 'READY_FOR_EXISTING_CRM_GATE', (),
                    _receipt_key(action, facts), calculations)


def review(action: str, facts: Mapping[str, Any]) -> Decision:
    """Authorize a *candidate* action; does not execute external actions.

    Facts must come from an up-to-date authorized source, not a model's guess.
    Exact matching and idempotency are enforced again inside the real CRM.
    """
    if not isinstance(facts, Mapping) or not isinstance(action, str) or action not in ALLOWED_ACTIONS:
        return Decision('unknown', False, 'UNKNOWN_ACTION')
    if _flag(facts, 'stopped') or _flag(facts, 'suppressed'):
        return _deny(action, 'STOP', ['no_stop'], facts)
    if _flag(facts, 'uncertain_delivery') or _flag(facts, 'duplicate_found'):
        return _deny(action, 'RECONCILE_DONT_RESEND', ['deduplicated'], facts)
    if not _evidence(facts) or not _flag(facts, 'snapshot_fresh'):
        return _deny(action, 'MISSING_CURRENT_EVIDENCE',
                     ['source_event_id', 'crm_revision', 'snapshot_fresh'], facts)

    requirements = {
        'first_email': ('mailbox_verified', 'recipient_verified', 'service_verified',
                        'locality_verified', 'individual_consent_verified',
                        'crm_invitation_eligible', 'outreach_window_allowed',
                        'crm_transport_gate_allowed', 'no_previous_invitation'),
        'reply_email': ('mailbox_verified', 'recipient_verified', 'thread_verified',
                        'latest_message_verified', 'reply_pending', 'no_prior_reply',
                        'specific_thread_permission'),
        'job_offer': ('lead_verified', 'service_verified', 'locality_verified',
                      'contractor_qualified', 'contractor_can_receive_job',
                      'no_active_competing_offer', 'crm_job_outbox_claimed'),
        'job_assignment': ('lead_verified', 'contractor_qualified', 'service_verified',
                           'locality_verified', 'quote_version_verified',
                           'contractor_quote_accepted', 'customer_quote_accepted',
                           'terms_match_exactly', 'payment_method_agreed',
                           'no_open_job_for_contractor', 'no_outstanding_balance',
                           'crm_assignment_gate_allowed'),
        'job_completion': ('job_verified', 'worker_completion_confirmed',
                           'customer_acceptance_confirmed', 'no_dispute',
                           'crm_completion_gate_allowed'),
        'reconcile_payment': ('job_verified', 'customer_acceptance_confirmed',
                              'payment_reference_matches', 'payment_amount_matches',
                              'payment_currency_matches', 'transaction_final',
                              'transaction_unique', 'crm_payment_gate_allowed'),
        'settlement_calculation': ('job_verified', 'customer_acceptance_confirmed',
                                   'financial_terms_signed', 'no_dispute',
                                   'crm_settlement_gate_allowed'),
    }
    if action == 'payout':
        # A payment provider needs a distinct, owner-approved, signed lane.
        return _deny(action, 'PAYMENT_TRANSFER_REQUIRES_SEPARATE_AUTHORIZATION',
                     ['owner_review', 'payment_provider_authorization'], facts)
    missing = [key for key in requirements[action] if not _flag(facts, key)]
    if action == 'first_email' and not _str(facts, 'outbox_id'):
        missing.append('outbox_id')
    if action == 'reply_email' and not _str(facts, 'thread_id'):
        missing.append('thread_id')
    if action in ('job_offer', 'job_assignment', 'job_completion',
                  'reconcile_payment', 'settlement_calculation') and not _str(facts, 'case_id'):
        missing.append('case_id')
    # Job code is produced by CRM only AFTER both parties accept and an
    # assignment is recorded. Requiring it beforehand deadlocks new jobs.
    if action in ('job_completion', 'reconcile_payment', 'settlement_calculation') and not _str(facts, 'job_code'):
        missing.append('job_code')
    if action == 'reconcile_payment' and not _str(facts, 'transaction_id'):
        missing.append('transaction_id')
    if missing:
        return _deny(action, 'NEEDS_PROOF_OR_APPROVAL', missing, facts)
    if action == 'first_email':
        # The CRM's atomic quota is still mandatory.
        last = facts.get('seconds_since_last_invite')
        count = facts.get('invites_this_hour')
        if type(last) is not int or last < 3600 or type(count) is not int or count != 0:
            return _deny(action, 'OUTREACH_LIMIT',
                         ['one_per_hour', 'min_3600_seconds'], facts)
        return _ok(action, facts)
    if action == 'job_assignment':
        if not (_money(facts, 'price_grosze', positive=True) and
                _money(facts, 'parts_grosze') and
                facts['parts_grosze'] <= facts['price_grosze']):
            return _deny(action, 'AMOUNT_NOT_CONFIRMED',
                         ['price_grosze', 'parts_grosze'], facts)
        return _ok(action, facts)
    if action in ('reconcile_payment', 'settlement_calculation'):
        if not (_money(facts, 'price_grosze', positive=True) and
                _money(facts, 'parts_grosze') and
                facts['parts_grosze'] <= facts['price_grosze']):
            return _deny(action, 'AMOUNT_NOT_CONFIRMED',
                         ['price_grosze', 'parts_grosze'], facts)
        # Never let a summary flag override contrary evidence in the same snapshot.
        checks = ('no_dispute', 'payment_amount_matches', 'payment_currency_matches',
                  'payment_reference_matches', 'transaction_final', 'transaction_unique',
                  'crm_payment_gate_allowed')
        conflicts = [k for k in checks if k in facts and facts[k] is not True]
        if 'currency' in facts and facts['currency'] != 'PLN':
            conflicts.append('currency')
        if conflicts:
            return _deny(action, 'CONFLICTING_EVIDENCE', conflicts, facts)
    if action == 'reconcile_payment':
        if facts.get('payment_confirmed_by_provider', True) is not True:
            return _deny(action, 'PAYMENT_NOT_BOOKED', ['payment_confirmed_by_provider'], facts)
        if facts.get('currency') != 'PLN' or facts.get('provider_status') not in ('COMPLETED', 'BOOKED'):
            return _deny(action, 'PAYMENT_NOT_BOOKED',
                         ['provider_status', 'currency'], facts)
    if action == 'settlement_calculation':
        route = facts.get('payment_route')
        if route == 'through_msw':
            if 'provider_status' in facts and facts['provider_status'] not in ('COMPLETED', 'BOOKED'):
                return _deny(action, 'PAYMENT_NOT_BOOKED', ['provider_status'], facts)
            if not _flag(facts, 'payment_confirmed_by_provider'):
                return _deny(action, 'PAYMENT_NOT_BOOKED',
                             ['payment_confirmed_by_provider'], facts)
        elif route == 'contractor_cash':
            if facts.get('payment_confirmed_by_provider') is True or 'provider_status' in facts:
                return _deny(action, 'CONFLICTING_EVIDENCE', ['payment_route'], facts)
            if not (_flag(facts, 'cash_method_signed_by_both')
                    and _flag(facts, 'contractor_cash_receipt_verified')):
                return _deny(action, 'CASH_RECEIPT_NOT_VERIFIED',
                             ['cash_method_signed_by_both',
                              'contractor_cash_receipt_verified'], facts)
        else:
            return _deny(action, 'PAYMENT_ROUTE_UNKNOWN', ['payment_route'], facts)
        mode = facts.get('terms_mode')
        if mode not in ('percentage', 'fixed'):
            return _deny(action, 'TERMS_UNKNOWN', ['terms_mode'], facts)
        profit = facts['price_grosze'] - facts['parts_grosze']
        if profit <= 0:
            return _deny(action, 'NONPOSITIVE_MARGIN', ['positive_profit'], facts)
        if mode == 'percentage':
            share = facts.get('worker_share_pct')
            if type(share) is not int or not 50 <= share <= 70 or facts.get('fixed_msw_fee_grosze') is not None:
                return _deny(action, 'INCONSISTENT_TERMS', ['signed_percentage_only'], facts)
            worker = int((Decimal(profit) * Decimal(share) / 100).quantize(
                Decimal(1), rounding=ROUND_HALF_UP))
            msw = profit - worker
        else:
            fee = facts.get('fixed_msw_fee_grosze')
            if not _money(facts, 'fixed_msw_fee_grosze') or fee > profit or facts.get('worker_share_pct') is not None:
                return _deny(action, 'INCONSISTENT_TERMS', ['signed_fixed_fee_only'], facts)
            msw, worker = fee, profit - fee
        return _ok(action, facts, {
            'worker_profit_grosze': worker,
            'msw_profit_grosze': msw,
            'parts_cost_grosze': facts['parts_grosze'],
            'method': mode, 'transfer_executed': 'NO',
        })
    return _ok(action, facts)


def status_digest(action: str, facts: Mapping[str, Any]) -> str:
    """Stable event-only digest, safe for audit logs without private content."""
    return _receipt_key(action, facts)
