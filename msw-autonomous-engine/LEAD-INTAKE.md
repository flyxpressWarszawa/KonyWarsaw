# Render lead intake candidate

This is an isolated, opt-in HTTP receiver. It is not started by the existing
`python -m msw_engine` worker and does not change the WordPress queue. A separate
Render web service with a persistent disk is required before any public form
can point to it. Do not mount the worker's live receipt journal as a second writer.

The receiver accepts `POST /v1/leads` with a UTF-8 JSON body under 16 KiB:

```json
{"schema":"msw.lead.v1","source":"mobilny-serwis-warszawa.pl","external_id":"stable-form-id","contact":{"phone":"+48123456789","email":""},"client_name":"Klient","service":"Serwis bramy","location":"Warszawa","description":"Opis usterki","contact_permission":true}
```

Only configured sources can submit. `X-MSW-Timestamp` is Unix seconds, within
five minutes of the receiver clock. `X-MSW-Signature` is `v1=` followed by the
lowercase SHA-256 HMAC of `timestamp + "." + exact request body`, with the
source's secret. Supply the source and secret only through the Render secret
`MSW_INTAKE_SECRETS_JSON`; allowlist the central domain and one satellite first. The
body's `source` participates in the signature. Never log the body or headers.

One `(source, external_id)` stores one exact body digest. An identical signed
retry returns the same committed receipt after an independent SQLite readback;
a changed payload with that identity returns HTTP 409. `GET /health` reports
only receiver readiness. The private file is `MSW_INTAKE_DATA_DIR/leads.sqlite3`,
with mode 0600; use a persistent disk and one instance. Start only in the new
web service with `python -m msw_engine.lead_intake` from this project directory.

This milestone proves durable intake locally, **not** delivery to Baza
Wykonawców. Before moving a production form, add an authenticated downstream
adapter with a separate delivery journal, matching Baza readback, retries that
reuse the source identity, a test with a non-customer synthetic event, and a
rollback to the previous form destination. Until then, no live client lead is
routed here and no job, message or payment is created from this database.

The opt-in delivery module uses the separate `MSW_LEAD_BAZA_SECRET`, signs the
exact stored body again for `/api/finance/ingest`, and accepts only a matching
`msw.lead-delivery.v1` Baza receipt. A timeout keeps the original event for a
safe idempotent retry; an explicit identity conflict is held. It starts only
with `MSW_LEAD_BAZA_DELIVERY_ENABLED=1`, after the Baza endpoint and service
authorization have passed a synthetic end-to-end test. The private Baza Site
may also require a Sites service authorization token; a temporary bypass token
is not an unattended long-term credential. Delivery remains off until a durable
authorized route is verified.

For a web service without a persistent disk, `python -m msw_engine.lead_proxy`
provides a strictly synchronous variant: it returns 200 to a signed source
only after Baza D1 returns a matching storage readback. A timeout or uncertain
result returns 503 and requires the source to retry the same external ID and
exact body. This variant needs a durable sender outbox; it never promises to
hold events on the ephemeral Render filesystem. Render Free web services can
spin down, so a paid always-on plan or a different always-on route is required
for a production form with the expected availability. No live forms use it yet.

## No-new-cost direct form candidate

The existing Free Render web service can host `GET /zgloszenie` and
`POST /v1/public-leads` on the same stateless proxy. This route is **off by
default**. To enable it, set `MSW_PUBLIC_FORM_ENABLED=1`,
`MSW_PUBLIC_FORM_SECRET` (random 32+ characters),
`MSW_TURNSTILE_SITE_KEY`, `MSW_TURNSTILE_SECRET`,
`MSW_TURNSTILE_HOSTNAME` (the exact Render host) and
`MSW_PRIVACY_URL` (verified HTTPS privacy page) only in Render environment
settings. The existing `MSW_INTAKE_SECRETS_JSON` must include
`mobilny-serwis-warszawa.pl`. Never put these values in Git or the page.

The form uses an HMAC-bound submission identity, consent, honeypot, bounded
fields and server-side Cloudflare Turnstile verification of success, hostname
and action. Before the browser sends a form, it stores only its opaque ID,
time, proof and a digest of the entered fields in same-origin local storage.
After browser closure it reuses that ID only when the user enters exactly the
same fields; no customer text or contact detail is stored in the browser's
retry record. A different body or expired two-hour proof blocks submission
and directs the user to contact MSW with the ID for manual reconciliation.
A retry sends the same event identity and exact normalized body.
The server returns success only after matching Baza D1 write/readback; Baza
unavailable means HTTP 503 with the form still displayed for retry, and a
changed payload under the same ID means 409. No messages, jobs or payments are
created by this route. Browser storage may be unavailable, cleared or shared;
the form fails closed if it cannot retain its ID before sending, and manual
reconciliation is required after storage loss or proof expiry. The Free service
may sleep or hit quotas: do not claim a guaranteed intake SLA. Before routing
real clients, verify the privacy link, Turnstile widget, cold start, 503 UX
and a synthetic write/readback/cleanup.

Enabling `MSW_PUBLIC_FORM_ENABLED=1` alone exposes only a synthetic test mode:
the form rejects customer details with 403. Only the exact fake identity
`Próba techniczna` / `probe@example.invalid` without a phone is accepted,
using a `probe-*` identity for the scoped Baza cleanup route. A separate
`MSW_PUBLIC_FORM_LIVE=1` is required for customer submissions. Do not set
the live flag until privacy disclosure for Render/Turnstile, widget behavior,
cold-start and retry evidence are complete. No customer form is linked to
this pilot.
