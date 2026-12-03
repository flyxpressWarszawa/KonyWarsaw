<?php
/**
 * Opt-in mirror of COMBO 38 leads to the Render intake. No customer message is sent.
 * Include from COMBO after MSWPC_Leads38 and MSWPC_Store are available.
 * Call enqueue($id) after Leads38::create has confirmed its local readback.
 * Call tick() from the existing COMBO cron; do not register another schedule.
 */
if (!defined('ABSPATH')) { exit; }

final class MSWPC_Render_Lead_Bridge {
    private const PREFIX = 'render_lead_v1_';
    private const CURSOR_KEY = 'render_lead_v1_scan_cursor';
    private const SOURCES = ['mobilny-serwis-warszawa.pl', 'wideodom.eu'];
    private const CENTRAL_SOURCE = 'mobilny-serwis-warszawa.pl';

    private static function enabled(): bool {
        return defined('MSWPC_RENDER_LEAD_ENABLED') && MSWPC_RENDER_LEAD_ENABLED === true;
    }
    private static function source(): string {
        return strtolower((string)wp_parse_url(home_url('/'), PHP_URL_HOST));
    }
    private static function configured(): bool {
        if (!self::enabled() || !in_array(self::source(), self::SOURCES, true)) return false;
        if (!defined('MSWPC_RENDER_LEAD_START_AT') || !is_int(MSWPC_RENDER_LEAD_START_AT)
            || MSWPC_RENDER_LEAD_START_AT < 1) return false;
        if (!defined('MSWPC_RENDER_LEAD_SECRET') || !is_string(MSWPC_RENDER_LEAD_SECRET)
            || strlen(MSWPC_RENDER_LEAD_SECRET) < 32) return false;
        if (!defined('MSWPC_RENDER_LEAD_ENDPOINT') || !is_string(MSWPC_RENDER_LEAD_ENDPOINT)) return false;
        $url = wp_parse_url(MSWPC_RENDER_LEAD_ENDPOINT);
        return is_array($url) && ($url['scheme'] ?? '') === 'https'
            && preg_match('/\A[a-z0-9-]+\.onrender\.com\z/D', (string)($url['host'] ?? '')) === 1
            && ($url['path'] ?? '') === '/v1/leads' && !isset($url['query']) && !isset($url['fragment'])
            && !isset($url['user']) && !isset($url['pass']) && !isset($url['port']);
    }
    /**
     * A signed runtime heartbeat is evidence only when the existing COMBO hook
     * is executing inside WordPress cron. Direct/manual method calls fail closed.
     */
    private static function cron_context_verified(): bool {
        if (!function_exists('current_filter') || !function_exists('wp_doing_cron')) return false;
        if (!defined('MSWPC_Core::CRON')) return false;
        $expected = constant('MSWPC_Core::CRON');
        return is_string($expected) && $expected !== ''
            && current_filter() === $expected && wp_doing_cron() === true;
    }
    private static function key(string $id): string { return self::PREFIX . $id; }
    private static function valid_id(string $id): bool {
        return preg_match('/\A[a-f0-9]{24}\z/D', $id) === 1;
    }
    private static function stored(string $id) {
        return MSWPC_Store::get_state(self::key($id), null);
    }

    /** A local record is copied and read back before any network attempt. */
    public static function enqueue(string $id): bool {
        if (!self::configured() || !self::valid_id($id)) return false;
        $lock = MSWPC_Store::lock('render-lead-' . $id, 30);
        if (!$lock) return false;
        try {
            $existing = self::stored($id);
            if (is_array($existing)) return ($existing['state'] ?? '') === 'delivered'
                ? self::acknowledged($id) : self::checked($existing) !== false;
            $lead = MSWPC_Leads38::load($id);
            if (!is_array($lead) || ($lead['schema'] ?? '') !== 'msw.lead38.v1'
                || ($lead['id'] ?? '') !== $id || !is_array($lead['data'] ?? null)) return false;
            if ((int)($lead['created_at'] ?? 0) < MSWPC_RENDER_LEAD_START_AT) return false;
            // Hub copies of satellite leads use another local ID. Only the original form site mirrors.
            if (($lead['source'] ?? '') !== untrailingslashit(home_url('/'))) return false;
            $d = $lead['data'];
            foreach (['name','email','phone','message','city','service'] as $field)
                if (!is_string($d[$field] ?? null)) return false;
            // This bridge is limited to already consented COMBO 38 submissions.
            $event = [
                'schema'=>'msw.lead.v1', 'source'=>self::source(), 'external_id'=>$id,
                'contact'=>['phone'=>$d['phone'], 'email'=>$d['email']],
                'client_name'=>$d['name'], 'service'=>$d['service'],
                'location'=>$d['city'], 'description'=>$d['message'], 'contact_permission'=>true
            ];
            $raw = wp_json_encode($event, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
            if (!is_string($raw) || strlen($raw) > 16384) return false;
            $cipher = MSWPC_Store::seal($raw);
            if (is_wp_error($cipher)) return false;
            $state = ['sha256'=>hash('sha256', $raw), 'cipher'=>$cipher, 'state'=>'pending',
                'attempts'=>0, 'next_attempt_at'=>0,
                // Immutable eligibility evidence. A later rollback or config outage must not
                // let COMBO cleanup remove an event that still lacks a verified Baza ACK.
                'source_created_at'=>(int)$lead['created_at'],
                'source_origin'=>(string)$lead['source'],
                'opt_in_start_at'=>MSWPC_RENDER_LEAD_START_AT];
            MSWPC_Store::set_state(self::key($id), $state);
            $saved = self::stored($id);
            return is_array($saved) && self::checked($saved) === $raw;
        } finally { MSWPC_Store::unlock('render-lead-' . $id, $lock); }
    }
    private static function checked(array $state) {
        if (!is_string($state['cipher'] ?? null) || !is_string($state['sha256'] ?? null)) return false;
        $raw = MSWPC_Store::open($state['cipher']);
        return is_string($raw) && hash_equals($state['sha256'], hash('sha256', $raw)) ? $raw : false;
    }

    /**
     * Prove the managed shared-secret path before each existing-cron delivery pass.
     * This request contains no lead, contact or queue identifier and creates no schedule.
     */
    public static function preflight(): array {
        if (!self::configured()) return ['state'=>'disabled'];
        if (self::source() !== self::CENTRAL_SOURCE) return ['state'=>'preflight_not_required'];
        $parts = wp_parse_url(MSWPC_RENDER_LEAD_ENDPOINT);
        if (!is_array($parts) || !is_string($parts['host'] ?? null)) {
            return ['state'=>'preflight_unverified'];
        }
        try {
            $nonce = bin2hex(random_bytes(16));
            $raw = wp_json_encode([
                'schema'=>'msw.combo-preflight.v1',
                'source'=>self::CENTRAL_SOURCE,
                'nonce'=>$nonce
            ], JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
        } catch (Throwable $e) {
            return ['state'=>'preflight_unverified'];
        }
        if (!is_string($raw) || strlen($raw) < 1 || strlen($raw) > 512) {
            return ['state'=>'preflight_unverified'];
        }
        $timestamp = (string)time();
        $signature = 'v1=' . hash_hmac('sha256', $timestamp . '.' . $raw, MSWPC_RENDER_LEAD_SECRET);
        $endpoint = 'https://' . $parts['host'] . '/v1/combo-preflight';
        $res = wp_safe_remote_post($endpoint, [
            'timeout'=>12, 'redirection'=>0, 'sslverify'=>true,
            'reject_unsafe_urls'=>true, 'limit_response_size'=>2048,
            'headers'=>['Content-Type'=>'application/json','X-MSW-Timestamp'=>$timestamp,
                'X-MSW-Signature'=>$signature], 'body'=>$raw
        ]);
        if (is_wp_error($res) || (int)wp_remote_retrieve_response_code($res) !== 200) {
            return ['state'=>'preflight_unverified'];
        }
        $receipt = json_decode((string)wp_remote_retrieve_body($res), true);
        $verified = is_array($receipt)
            && ($receipt['schema'] ?? '') === 'msw.combo-preflight-receipt.v1'
            && ($receipt['source'] ?? '') === self::CENTRAL_SOURCE
            && ($receipt['nonce'] ?? '') === $nonce
            && ($receipt['signature_verified'] ?? false) === true
            && is_string($receipt['body_sha256'] ?? null)
            && hash_equals(hash('sha256', $raw), $receipt['body_sha256']);
        return $verified
            ? ['state'=>'preflight_verified', 'nonce'=>$nonce]
            : ['state'=>'preflight_unverified'];
    }

    /**
     * Prove that the already-authorized central host cron reached this deploy.
     * The heartbeat contains no lead, contact or queue identifier and creates no schedule.
     */
    private static function send_cron_heartbeat(string $preflight_nonce): array {
        if (self::source() !== self::CENTRAL_SOURCE) return ['state'=>'cron_heartbeat_not_required'];
        $parts = wp_parse_url(MSWPC_RENDER_LEAD_ENDPOINT);
        if (!is_array($parts) || !is_string($parts['host'] ?? null)) {
            return ['state'=>'cron_heartbeat_unverified'];
        }
        try {
            $nonce = bin2hex(random_bytes(16));
            $raw = wp_json_encode([
                'schema'=>'msw.combo-cron-heartbeat.v1',
                'source'=>self::CENTRAL_SOURCE,
                'nonce'=>$nonce,
                'preflight_nonce'=>$preflight_nonce
            ], JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
        } catch (Throwable $e) {
            return ['state'=>'cron_heartbeat_unverified'];
        }
        if (!is_string($raw) || strlen($raw) < 1 || strlen($raw) > 512) {
            return ['state'=>'cron_heartbeat_unverified'];
        }
        $timestamp = (string)time();
        $signature = 'v1=' . hash_hmac('sha256', $timestamp . '.' . $raw, MSWPC_RENDER_LEAD_SECRET);
        $endpoint = 'https://' . $parts['host'] . '/v1/combo-cron-heartbeat';
        $res = wp_safe_remote_post($endpoint, [
            'timeout'=>12, 'redirection'=>0, 'sslverify'=>true,
            'reject_unsafe_urls'=>true, 'limit_response_size'=>2048,
            'headers'=>['Content-Type'=>'application/json','X-MSW-Timestamp'=>$timestamp,
                'X-MSW-Signature'=>$signature], 'body'=>$raw
        ]);
        if (is_wp_error($res) || (int)wp_remote_retrieve_response_code($res) !== 200) {
            return ['state'=>'cron_heartbeat_unverified'];
        }
        $receipt = json_decode((string)wp_remote_retrieve_body($res), true);
        $verified = is_array($receipt)
            && ($receipt['schema'] ?? '') === 'msw.combo-cron-heartbeat-receipt.v1'
            && ($receipt['source'] ?? '') === self::CENTRAL_SOURCE
            && ($receipt['nonce'] ?? '') === $nonce
            && ($receipt['preflight_nonce'] ?? '') === $preflight_nonce
            && ($receipt['signature_verified'] ?? false) === true
            && is_string($receipt['body_sha256'] ?? null)
            && hash_equals(hash('sha256', $raw), $receipt['body_sha256']);
        return ['state'=>$verified ? 'cron_heartbeat_verified' : 'cron_heartbeat_unverified'];
    }

    /** At most one lead attempt per existing cron tick. Unknown outcome stays pending. */
    public static function tick(): array {
        if (!self::configured()) return ['state'=>'disabled'];
        if (!self::cron_context_verified()) return ['state'=>'cron_context_unverified'];
        $preflight = self::preflight();
        if (!in_array(($preflight['state'] ?? ''),
                ['preflight_verified', 'preflight_not_required'], true)) return $preflight;
        $heartbeat = self::send_cron_heartbeat((string)($preflight['nonce'] ?? ''));
        if (($heartbeat['state'] ?? '') === 'cron_heartbeat_unverified') return $heartbeat;
        // Scan at most 50 records per tick, rotating across the whole local index.
        // A fixed last-50 window can permanently strand an older pending lead.
        $ids = array_keys(MSWPC_Leads38::index());
        $total = count($ids);
        if ($total === 0) return ['state'=>'idle'];
        $cursor = MSWPC_Store::get_state(self::CURSOR_KEY, null);
        $previous = is_array($cursor) && is_string($cursor['last_id'] ?? null)
            ? array_search($cursor['last_id'], $ids, true) : false;
        $start = $previous !== false ? ($previous + 1) % $total
            : (is_array($cursor) && is_int($cursor['next_index'] ?? null)
                && $cursor['next_index'] >= 0 ? $cursor['next_index'] % $total : max(0, $total - 50));
        $scanned = null;
        for ($offset = 0; $offset < min(50, $total); $offset++) {
            $position = ($start + $offset) % $total;
            $id = $ids[$position];
            $scanned = ['last_id'=>(string)$id, 'next_index'=>($position + 1) % $total];
            if (!self::valid_id((string)$id)) continue;
            $state = self::stored((string)$id);
            if (!is_array($state)) {
                self::enqueue((string)$id); // recovers a hook failure after a confirmed local write.
                $state = self::stored((string)$id);
            }
            if (!is_array($state)) continue;
            if (($state['state'] ?? '') === 'pending'
                && (int)($state['next_attempt_at'] ?? 0) <= time()) {
                if (!self::save_cursor($scanned)) return ['state'=>'cursor_uncertain'];
                return self::deliver((string)$id);
            }
        }
        if ($scanned !== null && !self::save_cursor($scanned)) return ['state'=>'cursor_uncertain'];
        return ['state'=>'idle'];
    }
    private static function save_cursor(array $cursor): bool {
        MSWPC_Store::set_state(self::CURSOR_KEY, $cursor);
        return MSWPC_Store::get_state(self::CURSOR_KEY, null) === $cursor;
    }
    private static function deliver(string $id): array {
        $lock = MSWPC_Store::lock('render-lead-' . $id, 30);
        if (!$lock) return ['state'=>'busy'];
        try {
            $state = self::stored($id);
            if (!is_array($state) || ($state['state'] ?? '') !== 'pending') return ['state'=>'not_pending'];
            $raw = self::checked($state);
            if ($raw === false) return ['state'=>'local_integrity_hold'];
            $timestamp = (string)time();
            $signature = 'v1=' . hash_hmac('sha256', $timestamp . '.' . $raw, MSWPC_RENDER_LEAD_SECRET);
            $res = wp_safe_remote_post(MSWPC_RENDER_LEAD_ENDPOINT, [
                'timeout'=>12, 'redirection'=>0, 'sslverify'=>true,
                'reject_unsafe_urls'=>true, 'limit_response_size'=>2048,
                'headers'=>['Content-Type'=>'application/json','X-MSW-Timestamp'=>$timestamp,
                    'X-MSW-Signature'=>$signature], 'body'=>$raw
            ]);
            if (is_wp_error($res)) return self::defer($id, $state);
            $code = (int)wp_remote_retrieve_response_code($res);
            if ($code === 409) {
                $state['state'] = 'held_conflict';
                MSWPC_Store::set_state(self::key($id), $state);
                return ['state'=>'held_conflict'];
            }
            if ($code !== 200) return self::defer($id, $state);
            $receipt = json_decode((string)wp_remote_retrieve_body($res), true);
            if (!is_array($receipt) || ($receipt['schema'] ?? '') !== 'msw.lead-receipt.v1'
                || ($receipt['source'] ?? '') !== self::source() || ($receipt['external_id'] ?? '') !== $id
                || ($receipt['stored'] ?? false) !== true || ($receipt['baza_readback_verified'] ?? false) !== true
                || !is_string($receipt['body_sha256'] ?? null)
                || !hash_equals($state['sha256'], $receipt['body_sha256'])) return self::defer($id, $state);
            $state['state'] = 'delivered';
            unset($state['cipher']); // No second copy of customer details after the Baza ACK.
            MSWPC_Store::set_state(self::key($id), $state);
            $saved = self::stored($id);
            return is_array($saved) && ($saved['state'] ?? '') === 'delivered'
                && ($saved['sha256'] ?? '') === hash('sha256', $raw)
                && !isset($saved['cipher']) ? ['state'=>'delivered_verified'] : ['state'=>'local_ack_uncertain'];
        } finally { MSWPC_Store::unlock('render-lead-' . $id, $lock); }
    }
    private static function defer(string $id, array $state): array {
        $attempts = min(20, (int)($state['attempts'] ?? 0) + 1);
        $state['attempts'] = $attempts;
        $state['next_attempt_at'] = time() + min(1800, 60 * (2 ** min(5, $attempts - 1)));
        MSWPC_Store::set_state(self::key($id), $state); // Exact cipher/body remains unchanged.
        $saved = self::stored($id);
        $confirmed = is_array($saved)
            && ($saved['state'] ?? '') === 'pending'
            && ($saved['attempts'] ?? null) === $attempts
            && ($saved['next_attempt_at'] ?? null) === $state['next_attempt_at']
            && ($saved['sha256'] ?? null) === ($state['sha256'] ?? null)
            && ($saved['cipher'] ?? null) === ($state['cipher'] ?? null)
            && self::checked($saved) !== false;
        return ['state'=>$confirmed ? 'retry_same_event' : 'retry_state_uncertain'];
    }
    /** COMBO cleanup should retain its record until this returns true. */
    public static function acknowledged(string $id): bool {
        $state = self::stored($id);
        return is_array($state) && ($state['state'] ?? '') === 'delivered'
            && is_string($state['sha256'] ?? null)
            && preg_match('/\A[a-f0-9]{64}\z/D', $state['sha256']) === 1 && !isset($state['cipher']);
    }
    public static function requires_retention(string $id, int $created_at, string $origin): bool {
        if (!self::valid_id($id)) return false;
        $state = self::stored($id);
        if (is_array($state)) {
            // Once opted in, retain fail-closed even if the bridge is disabled or its
            // endpoint/secret is temporarily unavailable. Rollback stops dispatch; it
            // must not silently authorize deletion of an unacknowledged source record.
            $metadata_match = ($state['source_created_at'] ?? null) === $created_at
                && ($state['source_origin'] ?? null) === $origin
                && is_int($state['opt_in_start_at'] ?? null)
                && $state['opt_in_start_at'] > 0
                && $created_at >= $state['opt_in_start_at'];
            if (!$metadata_match) return true;
            return !self::acknowledged($id);
        }
        return self::configured() && $created_at >= MSWPC_RENDER_LEAD_START_AT
            && $origin === untrailingslashit(home_url('/'));
    }
}
