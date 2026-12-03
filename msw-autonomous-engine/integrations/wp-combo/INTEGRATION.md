# COMBO 38 → Render lead bridge (candidate)

Source inspected read-only on 2026-12-02: central COMBO `class-leads38.php` SHA-256
`bc579db11928031ce56ea3549ff4694ba9e4afe0c462c5882a1eea99bc708c8c`;
`class-store.php` SHA-256 `8ed9b5ce3970bcd31f37b477b7ff47580cd30a47706b2d102004771035bc1b02`.
Recheck these preimages before applying any production change. The central copy is not
proof that the satellite has identical code.

COMBO 38 already persists each form submission encrypted with a derived 24-character
ID, readback and retry state. Do not start a parallel customer form or Telegram send.
This module copies the normalized, consented lead into a separate encrypted pending
record. Only a matching Render receipt with Baza readback clears the pending body.
It mirrors only submissions created locally after the configured start time. A hub
copy of a satellite lead is skipped to avoid duplicating the satellite mirror.

Integration in the actual COMBO release, after checking the satellite preimage:

1. Include `class-render-lead-bridge.php` after `class-leads38.php` and `class-store.php`.
   Register `MSWPC_Render_Lead_Bridge::enqueue` on `mswpc_lead38_saved` and
   `MSWPC_Render_Lead_Bridge::tick` on `MSWPC_Core::CRON` at priority 90.
2. In `MSWPC_Leads38::create`, after `save` and `append` both succeed, invoke
   `do_action('mswpc_lead38_saved', $id)` once. Keep the existing form result
   independent of bridge errors; the existing cron can recover from a missed hook.
3. Before `cleanup` deletes a confirmed lead, skip it when
   `MSWPC_Render_Lead_Bridge::requires_retention($id, (int)$r['created_at'], (string)$r['source'])`
   returns true. Never delete an unconfirmed mirror after 30 days.
4. Configure the opt-in constants in private server configuration:
   `MSWPC_RENDER_LEAD_ENABLED=true`, `MSWPC_RENDER_LEAD_START_AT=<Unix timestamp>`,
   `MSWPC_RENDER_LEAD_ENDPOINT=<specific HTTPS onrender.com /v1/leads URL>`,
   `MSWPC_RENDER_LEAD_SECRET=<32+ byte secret>`. Set the corresponding source secret
   only in Render's environment. Do not commit credentials. Enable on one source
   only after Render → Baza authorization and a reversible synthetic receipt test.

The module does not run without the constants and integration hooks. The bounded
cron scan covers the newest 50 COMBO records only as a hook-failure recovery path;
capacity and cleanup need production proof before a wider rollout. A 503 or
uncertain transport leaves the exact encrypted body pending with bounded 1–30 minute
backoff, while a 409 holds it
for review. A verified ACK removes the second copy of customer details, retaining
only a digest tombstone. No customer messages are sent by this bridge.
