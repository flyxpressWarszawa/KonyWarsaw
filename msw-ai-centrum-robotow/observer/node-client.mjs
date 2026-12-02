import { createHmac, randomUUID } from "node:crypto";

const EVENT_TYPES = new Set([
  "mcp.tool.completed", "mcp.tool.failed", "server.health",
  "workflow.completed", "workflow.failed", "content.edit.metadata",
  "deployment.state", "system.error", "task.receipt",
]);
const STATUSES = new Set(["ok", "error", "pending", "blocked", "unknown"]);
const SOURCE_ID = /^[a-z0-9][a-z0-9._-]{0,63}$/;

/** Send only bounded event metadata. Never pass prompts, results, customer data, or secrets. */
export async function emitObserverEvent({
  baseUrl = process.env.MSW_OBSERVER_URL,
  sourceId = process.env.MSW_OBSERVER_SOURCE_ID,
  secret = process.env.MSW_OBSERVER_SECRET,
  eventType,
  status,
  correlationId = null,
  eventId = randomUUID(),
  occurredAt = new Date().toISOString(),
}) {
  if (!baseUrl || !sourceId || !secret || Buffer.byteLength(secret, "utf8") < 32) {
    throw new Error("Observer source configuration is incomplete");
  }
  if (!SOURCE_ID.test(sourceId) || !EVENT_TYPES.has(eventType) || !STATUSES.has(status)) {
    throw new Error("Observer metadata is outside the allowed schema");
  }
  const endpoint = new URL("/msw-ai-centrum-robotow/api/v1/observer/events", baseUrl);
  if (endpoint.protocol !== "https:" || endpoint.username || endpoint.password) {
    throw new Error("Observer endpoint must use HTTPS");
  }
  const payload = { event_id: eventId, event_type: eventType, status, occurred_at: occurredAt };
  if (correlationId) payload.correlation_id = correlationId;
  const body = JSON.stringify(payload);
  const timestamp = Math.floor(Date.now() / 1000).toString();
  const signature = createHmac("sha256", secret)
    .update(timestamp).update(".").update(sourceId).update(".").update(body).digest("hex");
  const response = await fetch(endpoint, {
    method: "POST",
    headers: {
      "content-type": "application/json",
      "x-msw-observer-source": sourceId,
      "x-msw-observer-timestamp": timestamp,
      "x-msw-observer-signature": signature,
    },
    body,
    signal: AbortSignal.timeout(3000),
  });
  if (response.status !== 202) {
    throw new Error(`Observer rejected event (HTTP ${response.status})`);
  }
  return await response.json();
}
