"""Synthetic regression tests for the Hermes contractor policy gate."""
import unittest
from msw_engine.hermes_business_policy import review


BASE = dict(source_event_id='event-test', crm_revision='rev-test', snapshot_fresh=True,
            case_id='case-test', job_code='job-test', contact_id='contractor-test',
            outbox_id='outbox-test', thread_id='thread-test',
            price_grosze=150000, parts_grosze=30000)
REQUIRED = {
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
                               'crm_settlement_gate_allowed')
}


def proof(action):
    row = {**BASE, **{k: True for k in REQUIRED[action]}}
    if action == 'first_email':
        row.update(seconds_since_last_invite=4000, invites_this_hour=0)
    if action == 'reconcile_payment':
        row.update(currency='PLN', provider_status='BOOKED', transaction_id='tx-test')
    if action == 'settlement_calculation':
        row.update(payment_route='through_msw',
                   payment_confirmed_by_provider=True,
                   terms_mode='percentage', worker_share_pct=70)
    return row


class HermesBusinessPolicyTests(unittest.TestCase):
    def test_all_permitted_only_with_evidence(self):
        for name in REQUIRED:
            with self.subTest(name=name):
                self.assertTrue(review(name, proof(name)).permitted)
                self.assertFalse(review(name, proof(name)).as_dict()['external_action_performed'])

    def test_no_consent_or_spam(self):
        row = proof('first_email')
        row['individual_consent_verified'] = False
        self.assertFalse(review('first_email', row).permitted)
        row = proof('first_email')
        row['seconds_since_last_invite'] = 1
        self.assertEqual(review('first_email', row).code, 'OUTREACH_LIMIT')

    def test_stop_and_uncertainty(self):
        for key in ('stopped', 'uncertain_delivery'):
            row = proof('reply_email')
            row[key] = True
            self.assertFalse(review('reply_email', row).permitted)

    def test_no_faked_confirmations(self):
        row = proof('job_assignment')
        row['customer_quote_accepted'] = 'true'
        self.assertFalse(review('job_assignment', row).permitted)

    def test_both_parties_required(self):
        row = proof('job_assignment')
        row['contractor_quote_accepted'] = False
        self.assertFalse(review('job_assignment', row).permitted)
        row = proof('job_assignment')
        row['no_outstanding_balance'] = False
        self.assertFalse(review('job_assignment', row).permitted)

    def test_customer_acceptance_required(self):
        row = proof('job_completion')
        row['customer_acceptance_confirmed'] = False
        self.assertFalse(review('job_completion', row).permitted)

    def test_no_pending_payments(self):
        row = proof('reconcile_payment')
        row['provider_status'] = 'PENDING'
        self.assertFalse(review('reconcile_payment', row).permitted)

    def test_percentage_70_30_after_parts(self):
        amount = review('settlement_calculation', proof('settlement_calculation')).calculations
        self.assertEqual(amount['worker_profit_grosze'], 84000)
        self.assertEqual(amount['msw_profit_grosze'], 36000)

    def test_cash_evidence_and_exclusive_fixed_fee(self):
        row = proof('settlement_calculation')
        row.update(payment_route='contractor_cash', payment_confirmed_by_provider=False)
        self.assertFalse(review('settlement_calculation', row).permitted)
        row.update(cash_method_signed_by_both=True,
                   contractor_cash_receipt_verified=True,
                   terms_mode='fixed', fixed_msw_fee_grosze=10000, worker_share_pct=None)
        self.assertEqual(review('settlement_calculation', row).calculations['msw_profit_grosze'], 10000)
        row['worker_share_pct'] = 70
        self.assertFalse(review('settlement_calculation', row).permitted)

    def test_assignment_without_job_code(self):
        # The CRM creates a job code only after exact acceptance by both sides.
        row = proof('job_assignment')
        row.pop('job_code')
        self.assertTrue(review('job_assignment', row).permitted)
        row.pop('case_id')
        self.assertFalse(review('job_assignment', row).permitted)

    def test_completion_cannot_skip_job_code(self):
        row = proof('job_completion')
        row.pop('job_code')
        self.assertFalse(review('job_completion', row).permitted)

    def test_never_transfer_money(self):
        row = proof('settlement_calculation')
        row['owner_approved'] = True
        self.assertEqual(review('payout', row).code,
                         'PAYMENT_TRANSFER_REQUIRES_SEPARATE_AUTHORIZATION')

    def test_receipt_key_excludes_email_body(self):
        row = proof('reply_email')
        row.update(email='private@example.com', body='private')
        first = review('reply_email', row).receipt_key
        row.update(email='another@example.com', body='changed')
        self.assertEqual(first, review('reply_email', row).receipt_key)
        row['source_event_id'] = 'another-event'
        self.assertNotEqual(first, review('reply_email', row).receipt_key)


class SignedWorkerGateTests(unittest.TestCase):
    def test_worker_accepts_only_code_facts(self):
        from pathlib import Path
        from msw_engine.tasks import hermes_business_guard
        row = proof('job_assignment')
        result = hermes_business_guard({'action': 'job_assignment', 'facts': row}, Path('.'))
        self.assertTrue(result['permitted'])
        self.assertFalse(result['external_action_performed'])

    def test_worker_rejects_contact_data(self):
        from pathlib import Path
        from msw_engine.tasks import TaskError, hermes_business_guard
        row = proof('reply_email')
        row['email'] = 'personal@example.com'
        with self.assertRaises(TaskError):
            hermes_business_guard({'action': 'reply_email', 'facts': row}, Path('.'))
        row = proof('reply_email')
        row['source_event_id'] = 'someone@example.com'
        with self.assertRaises(TaskError):
            hermes_business_guard({'action': 'reply_email', 'facts': row}, Path('.'))

    def test_worker_rejects_string_consent(self):
        from pathlib import Path
        from msw_engine.tasks import TaskError, hermes_business_guard
        row = proof('first_email')
        row['individual_consent_verified'] = 'yes'
        with self.assertRaises(TaskError):
            hermes_business_guard({'action': 'first_email', 'facts': row}, Path('.'))


class PolicyRuntimeSmokeTests(unittest.TestCase):
    def test_feature_flag_off(self):
        import os
        from unittest.mock import patch
        from msw_engine.hermes_policy_probe import run
        with patch.dict(os.environ, {"MSW_HERMES_POLICY_ENABLED": "0"}):
            self.assertEqual(run()["state"], "disabled")

    def test_startup_receipt_uses_safe_keyword(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        text = (root / "msw_engine" / "__main__.py").read_text()
        self.assertIn('startup_event("hermes_policy_probe_readback", probe=policy_receipt)', text)
        self.assertNotIn('startup_event("hermes_policy_probe_readback", **policy_receipt)', text)

    def test_feature_flag_on_no_external_actions(self):
        import os
        from unittest.mock import patch
        from msw_engine.hermes_policy_probe import run
        with patch.dict(os.environ, {"MSW_HERMES_POLICY_ENABLED": "1",
                                     "MSW_RUNTIME_MODE": "render-free"}):
            result = run()
            self.assertEqual(result["state"], "ready_local_only")
            self.assertTrue(result["capability_registered"])
            self.assertEqual(result["synthetic_checks_passed"], 4)
            self.assertFalse(result["outbound_action_performed"])
            self.assertFalse(result["payments_performed"])


class ContradictionTests(unittest.TestCase):
    def test_financial_conflicts_block_payment_and_calculation(self):
        for kind in ("reconcile_payment", "settlement_calculation"):
            for key, value in (("no_dispute", False), ("provider_status", "PENDING"),
                               ("currency", "EUR"), ("transaction_final", False),
                               ("payment_reference_matches", False), ("transaction_unique", False),
                               ("payment_confirmed_by_provider", False)):
                with self.subTest(kind=kind, key=key):
                    out = review(kind, dict(proof(kind), **{key: value})).as_dict()
                    self.assertFalse(out["permitted"])
                    self.assertFalse(out["external_action_performed"])
                    self.assertEqual(out["calculations"], {})

    def test_no_contact_values_or_unknown_action_echo(self):
        from pathlib import Path
        from msw_engine.tasks import hermes_business_guard, TaskError
        for payload in [
            {"action": "synthetic@example.invalid", "facts": {}},
            {"action": "job_offer", "facts": dict(proof("job_offer"), case_id="123 456 789")},
            {"action": "job_offer", "facts": dict(proof("job_offer"), contact_id="123456789")},
            {"action": "job_offer", "facts": dict(proof("job_offer"), contact_id="123-456-789")},
            {"action": "job_offer", "facts": dict(proof("job_offer"), email="synthetic@example.invalid")},
        ]:
            with self.assertRaises(TaskError):
                hermes_business_guard(payload, Path("."))
        self.assertEqual(review("synthetic@example.invalid", {}).action, "unknown")

    def test_invite_count_must_not_be_boolean(self):
        self.assertFalse(review("first_email", dict(proof("first_email"), invites_this_hour=False)).permitted)


if __name__ == '__main__':
    unittest.main()
