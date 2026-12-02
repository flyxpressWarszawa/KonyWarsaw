# MSW Hermes Observer Bridge

## Scope

This bridge transports operational metadata from explicitly integrated MSW processes to an existing PostgreSQL-backed service. It does not record prompts, model responses, customer records, form bodies, IP addresses, cookies, credentials, or arbitrary text. It does not execute commands or change production systems.

The backend accepts events only for source IDs configured in the server-only `OBSERVER_SOURCE_SECRETS_JSON`. Each source has a unique HMAC secret. Hermes has a different server-only `OBSERVER_HERMES_SECRET` for the pull and receipt endpoints.

## Event format

`POST /msw-ai-centrum-robotow/api/v1/observer/events`

Body is JSON with exactly these fields:

```json
{
  "event_id": "4b9d4375-943e-4e26-a092-658828f49d3e",
  "event_type": "mcp.tool.completed",
  "status": "ok",
  "occurred_at": "2026-12-02T21:00:00Z",
  "correlation_id": "1dc702bf-d3ca-4b9a-86fe-0662fab0147c"
}
```

Allowed event types: `mcp.tool.completed`, `mcp.tool.failed`, `server.health`, `workflow.completed`, `workflow.failed`, `content.edit.metadata`, `deployment.state`, `system.error`, and `task.receipt`.

Allowed statuses: `ok`, `error`, `pending`, `blocked`, and `unknown`. `correlation_id` is optional. Unknown fields are rejected, which prevents accidental ingestion of content fields.

Headers:

- `X-MSW-Observer-Source`: configured source ID, such as `wordpress-combo`.
- `X-MSW-Observer-Timestamp`: Unix time in seconds.
- `X-MSW-Observer-Signature`: lowercase hex HMAC-SHA256.

The signature is calculated over the exact bytes transmitted:

```
HMAC_SHA256(source_secret, timestamp + "." + source_id + "." + raw_request_body)
```

The request is rejected if the signature is invalid, the timestamp is outside five minutes, the body exceeds 16 KiB, or the source is not configured. Reusing the same source/event ID and same metadata is idempotent; reusing it for different metadata returns 409. Each source is capped at 240 accepted events per minute.

## Hermes feed

Hermes uses the bearer token in `OBSERVER_HERMES_SECRET`:

- `GET /msw-ai-centrum-robotow/api/v1/observer/events/pending?limit=100` returns up to 500 unacknowledged metadata events in recorded order.
- `POST /msw-ai-centrum-robotow/api/v1/observer/events/{source_id}/{event_id}/ack` with `{"receipt_id":"<UUID>"}` records Hermes receipt.

The feed is at-least-once. Hermes must acknowledge only after it has stored a receipt; a duplicate poll is expected until that happens. The API response explicitly says the receipt does not prove a business effect or that Hermes learned from the event.

## Configuration

Set these as private server variables in Render. Generate unrelated random values of at least 32 bytes for every source; do not reuse API keys.

```json
OBSERVER_SOURCE_SECRETS_JSON={"chatgpt-mcp":"<unique-random-secret>","wordpress-combo":"<different-random-secret>","render-worker":"<another-random-secret>"}
OBSERVER_HERMES_SECRET=<separate-random-secret-for-Hermes-only>
```

The Blueprint declares these as unsynchronized secrets and leaves them unset. The service reports them as `needs_configuration` until an operator configures them. The repository and this document contain placeholders only.

## Integration gates

The receiver and poll API are only one part of the bridge. Reusable server-side emitters are included in `observer/node-client.mjs`, `observer/python_client.py`, and `observer/wordpress-client.php`. They do not install themselves into any process. The following integrations still require source-side hooks and credentials:

1. ChatGPT's managed MCP host must call the Node emitter from server-side tool wrappers. No global hook can observe unrelated ChatGPT conversations.
2. COMBO/WordPress must include the PHP helper and call it server-side with its own HMAC secret. Current editorial metadata events do not automatically upload to this service.
3. Render workers must call the Python emitter for health and workflow metadata. Logs and environment variables are not ingested automatically.
4. The Hermes worker must poll this feed and acknowledge authenticated receipts. This PR does not modify the active Hermes worker.

Do not enable a source until its hook is reviewed and tested with synthetic metadata. Do not enable the Hermes feed until the exact worker identity is bound to the private token. Keep production actions and paid model calls out of the observer path.
