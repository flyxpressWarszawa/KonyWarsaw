# Hermes — operations guard v1 (MSW)

## Role and boundaries

This is a deterministic, **read-only preflight** for the *existing* private
MSW contractor CRM. It is not a new database, e-mail transport, scheduler,
payment integration, or source of consent. It must not be used to imply that
a contractor accepted work, a customer accepted a quote, or money arrived.

Canonical sources:
- Current private CRM operator guide and `dispatch_protocol v4`.
- CRM `case_messages`, `dispatch`, `outbox`, `outreach_gate`,
  `contractor_updates`, contact and job ledger.
- Authorized Gmail message/thread IDs, company SMTP receipts, and *booked*
  payment references in the original finance module.
- Hermes `crm / assignments` and `settle / settlements` are readback
  observers; they are not proofs that either party accepted a job.

## What code does

`msw_engine.hermes_business_policy.review(action, facts)` produces a
signed-source-compatible **decision only**, not a change to any external system.

Supported actions:
1. `first_email`: individual consent, relevance, verified recipient and
   source, live CRM permission, one invitation per hour, no previous invitation.
2. `reply_email`: actual received message, verified sender/thread and
   message-level permission, no duplicate, STOP or uncertainty.
3. `job_offer`: real lead, exact skills and locality, qualified contractor,
   valid existing job outbox claim.
4. `job_assignment`: same quote version and actual acceptance by both sides,
   agreed amount, payment method, no open job/balance, CRM assignment gate.
5. `job_completion`: verified job completion and customer acceptance.
6. `reconcile_payment`: exact match with a completed/booked transaction and
   provider ID, no duplicated or pending transfer.
7. `settlement_calculation`: after verified MSW receipt, or after previously
   agreed cash collection with verified contractor cash receipt. Percentage and
   fixed-fee modes are mutually exclusive. Integer grosz amounts.
8. `payout`: always HOLD, requiring separate owner authorization and
   authenticated payment provider operation. The module **cannot transfer**.

## How to integrate

Production worker code on the feature branch has an optional capability
`hermes.policy.review` in the signed WordPress task handler.
It is disabled by default; it becomes visible only after a reviewed deployment
with `MSW_HERMES_POLICY_ENABLED=1`. The current WordPress bridge must
also be configured to issue the capability; pushing code alone does neither.

1. Read the CRM's current operator guide at runtime. It is more authoritative
   than this repository document.
2. Fetch a fresh, **authorized** CRM snapshot and construct only the
   explicitly allowed metadata/code/boolean fields. Do not feed contact names,
   email addresses, full message bodies, locations, or customer data to Hermes
   model contexts or into the worker task.
3. Call `review` (or signed `hermes.policy.review`) immediately before
   proposing an irreversible operation.
4. If permitted, use ONLY the existing CRM's atomic lease, live STOP/permission
   check, and message / job / settlement-specific gates. Rerun the preflight
   on new state before finalizing. An `allowed` decision never replaces them.
5. If uncertain: reconcile from the actual provider ID. Never resend under a
   new job ID or silently mark a payment as complete.
6. Verify CRM readback separately from Gmail/SMTP readback. Accepted by the
   sender is **not** recipient delivery, and customer message is **not** a
   completed bank transfer.

## Deployment and acceptance

No production deployment is claimed by this branch. Existing Render workers
currently have a custom, unrelated startup process; do not overwrite it.

Acceptance checklist:
- Code review of current worker branch and any concurrent deploys.
- Offline synthetic regression tests:
  `python -m unittest tests.test_hermes_business_policy -v`.
- Signed preflight on an isolated synthetic job; confirm no outbound email,
  no contact changes, no assignment and no provider charges.
- Readback of existing case and payment queues in their original CRM.
- Only then allow a scoped production rollout with a rollback plan.
- Never purchase resources, enable money transfers, or bypass account terms.

The owner-approved hourly ChatGPT workflows are a **separate** already-active
operational mechanism; they use the existing CRM directly. Do not create a
second contact crawler or duplicate those schedules.
