<?php
/**
 * Include server-side in an MSW WordPress integration.
 * Define MSW_OBSERVER_URL, MSW_OBSERVER_SOURCE_ID, and MSW_OBSERVER_SECRET in wp-config.php.
 * Do not pass content, prompts, responses, customer data, or credentials to this function.
 */
function msw_observer_emit_metadata(string $event_type, string $status, ?string $correlation_id = null): bool {
    if (!defined('MSW_OBSERVER_URL') || !defined('MSW_OBSERVER_SOURCE_ID') || !defined('MSW_OBSERVER_SECRET')) {
        return false;
    }
    $allowed_types = [
        'mcp.tool.completed', 'mcp.tool.failed', 'server.health',
        'workflow.completed', 'workflow.failed', 'content.edit.metadata',
        'deployment.state', 'system.error', 'task.receipt',
    ];
    $allowed_statuses = ['ok', 'error', 'pending', 'blocked', 'unknown'];
    $source_id = (string) MSW_OBSERVER_SOURCE_ID;
    $secret = (string) MSW_OBSERVER_SECRET;
    if (!preg_match('/^[a-z0-9][a-z0-9._-]{0,63}$/', $source_id)
        || strlen($secret) < 32
        || !in_array($event_type, $allowed_types, true)
        || !in_array($status, $allowed_statuses, true)) {
        return false;
    }
    $payload = [
        'event_id' => wp_generate_uuid4(),
        'event_type' => $event_type,
        'status' => $status,
        'occurred_at' => gmdate('Y-m-d\\TH:i:s\\Z'),
    ];
    if ($correlation_id !== null && $correlation_id !== '') {
        $payload['correlation_id'] = $correlation_id;
    }
    $body = wp_json_encode($payload, JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE);
    if (!is_string($body)) {
        return false;
    }
    $timestamp = (string) time();
    $base = rtrim((string) MSW_OBSERVER_URL, '/');
    $parts = wp_parse_url($base);
    if (!is_array($parts) || ($parts['scheme'] ?? '') !== 'https' || empty($parts['host'])
        || isset($parts['user']) || isset($parts['pass'])) {
        return false;
    }
    $signature = hash_hmac('sha256', $timestamp . '.' . $source_id . '.' . $body, $secret);
    $response = wp_remote_post(
        $base . '/msw-ai-centrum-robotow/api/v1/observer/events',
        [
            'timeout' => 3,
            'redirection' => 0,
            'headers' => [
                'Content-Type' => 'application/json',
                'X-MSW-Observer-Source' => $source_id,
                'X-MSW-Observer-Timestamp' => $timestamp,
                'X-MSW-Observer-Signature' => $signature,
            ],
            'body' => $body,
        ]
    );
    return !is_wp_error($response) && wp_remote_retrieve_response_code($response) === 202;
}
