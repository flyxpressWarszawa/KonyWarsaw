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
