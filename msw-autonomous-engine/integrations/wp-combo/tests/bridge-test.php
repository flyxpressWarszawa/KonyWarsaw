<?php
define('ABSPATH', __DIR__);
define('MSWPC_RENDER_LEAD_ENABLED', true);
define('MSWPC_RENDER_LEAD_START_AT', 100);
define('MSWPC_RENDER_LEAD_SECRET', str_repeat('s', 40));
define('MSWPC_RENDER_LEAD_ENDPOINT', 'https://msw-lead-pilot.onrender.com/v1/leads');

function home_url($path) { return 'https://mobilny-serwis-warszawa.pl/'; }
function untrailingslashit($value) { return rtrim($value, '/'); }
function wp_parse_url($value, $part = -1) { return parse_url($value, $part); }
function wp_json_encode($value, $flags = 0) { return json_encode($value, $flags | JSON_THROW_ON_ERROR); }
function is_wp_error($value) { return false; }
function wp_remote_retrieve_response_code($value) { return $value['code']; }
function wp_remote_retrieve_body($value) { return $value['body']; }
function check($value, $message) { if (!$value) throw new RuntimeException($message); }

final class MSWPC_Core {
    public const CRON = 'mswpc_existing_cron';
}
$GLOBALS['doing_cron'] = false;
$GLOBALS['current_filter'] = '';
function wp_doing_cron() { return $GLOBALS['doing_cron']; }
function current_filter() { return $GLOBALS['current_filter']; }

final class MSWPC_Store {
    public static array $state = [];
    public static ?string $drop_next_key = null;
    public static function get_state($key, $default = null) { return self::$state[$key] ?? $default; }
    public static function set_state($key, $value) {
        if (self::$drop_next_key === $key) { self::$drop_next_key = null; return; }
        self::$state[$key] = $value;
    }
    public static function seal($raw) { return base64_encode($raw); }
    public static function open($cipher) { return base64_decode($cipher, true); }
    public static function lock($key, $ttl) { return 'owned'; }
    public static function unlock($key, $token) {}
}
final class MSWPC_Leads38 {
    public static array $rows = [];
    public static function load($id) { return self::$rows[$id] ?? null; }
    public static function index() { return array_fill_keys(array_keys(self::$rows), 120); }
}

$id = str_repeat('a', 24);
$data = ['name'=>'Test', 'email'=>'test@example.invalid', 'phone'=>'', 'message'=>str_repeat('x', 30),
         'city'=>'Warszawa', 'service'=>'inne', 'preferred'=>'email'];
MSWPC_Leads38::$rows[$id] = ['schema'=>'msw.lead38.v1','id'=>$id,'data'=>$data,
    'source'=>'https://mobilny-serwis-warszawa.pl','created_at'=>120,'state'=>'local_pending'];
$GLOBALS['responses'] = [503, 503, 200];
$GLOBALS['sent'] = [];
$GLOBALS['heartbeat_responses'] = [];
$GLOBALS['heartbeats'] = [];
$GLOBALS['preflight_responses'] = [];
$GLOBALS['preflights'] = [];
function wp_safe_remote_post($url, $options) {
    $sig = 'v1=' . hash_hmac('sha256', $options['headers']['X-MSW-Timestamp'] . '.' . $options['body'], MSWPC_RENDER_LEAD_SECRET);
    check(hash_equals($sig, $options['headers']['X-MSW-Signature']), 'bad request signature');
    if ($url === 'https://msw-lead-pilot.onrender.com/v1/combo-preflight') {
        $event = json_decode($options['body'], true);
        check(is_array($event) && array_keys($event) === ['schema','source','nonce'],
            'preflight exposed lead or queue fields');
        check($event['schema'] === 'msw.combo-preflight.v1', 'bad preflight schema');
        check($event['source'] === 'mobilny-serwis-warszawa.pl', 'bad preflight source');
        check(is_string($event['nonce']) && preg_match('/\\A[a-f0-9]{32}\\z/D', $event['nonce']) === 1,
            'bad preflight nonce');
        $GLOBALS['preflights'][] = $options['body'];
        $status = $GLOBALS['preflight_responses']
            ? array_shift($GLOBALS['preflight_responses']) : 200;
        return ['code'=>$status === 'mismatch' ? 200 : $status,
            'body'=>($status === 200 || $status === 'mismatch') ? json_encode([
                'schema'=>'msw.combo-preflight-receipt.v1',
                'source'=>$event['source'], 'nonce'=>$event['nonce'],
                'body_sha256'=>$status === 'mismatch' ? str_repeat('0', 64)
                    : hash('sha256', $options['body']),
                'signature_verified'=>true
            ]) : '{}'];
    }
    if ($url === 'https://msw-lead-pilot.onrender.com/v1/combo-cron-heartbeat') {
        $event = json_decode($options['body'], true);
        check(is_array($event)
            && array_keys($event) === ['schema','source','nonce','preflight_nonce'],
            'heartbeat sequence fields changed');
        check($event['schema'] === 'msw.combo-cron-heartbeat.v1', 'bad heartbeat schema');
        check($event['source'] === 'mobilny-serwis-warszawa.pl', 'bad heartbeat source');
        check(is_string($event['nonce']) && preg_match('/\\A[a-f0-9]{32}\\z/D', $event['nonce']) === 1,
            'bad heartbeat nonce');
        check(is_string($event['preflight_nonce'])
            && preg_match('/\\A[a-f0-9]{32}\\z/D', $event['preflight_nonce']) === 1,
            'bad heartbeat preflight nonce');
        $last_preflight = json_decode((string)end($GLOBALS['preflights']), true);
        check(($last_preflight['nonce'] ?? '') === $event['preflight_nonce'],
            'heartbeat not bound to immediately preceding preflight');
        $GLOBALS['heartbeats'][] = $options['body'];
        $status = $GLOBALS['heartbeat_responses']
            ? array_shift($GLOBALS['heartbeat_responses']) : 200;
        return ['code'=>$status, 'body'=>$status === 200 ? json_encode([
            'schema'=>'msw.combo-cron-heartbeat-receipt.v1',
            'source'=>$event['source'], 'nonce'=>$event['nonce'],
            'preflight_nonce'=>$event['preflight_nonce'],
            'body_sha256'=>hash('sha256', $options['body']),
            'signature_verified'=>true
        ]) : '{}'];
    }
    check($url === MSWPC_RENDER_LEAD_ENDPOINT, 'unexpected endpoint');
    $GLOBALS['sent'][] = $options['body'];
    $status = array_shift($GLOBALS['responses']);
    $event = json_decode($options['body'], true);
    return ['code'=>$status === 'mismatch' ? 200 : $status, 'body'=>($status === 200 || $status === 'mismatch') ? json_encode([
        'schema'=>'msw.lead-receipt.v1','source'=>$event['source'],'external_id'=>$event['external_id'],
        'body_sha256'=>$status === 'mismatch' ? str_repeat('0', 64) : hash('sha256', $options['body']),
        'stored'=>true, 'baza_readback_verified'=>true
    ]) : '{}'];
}
require dirname(__DIR__) . '/class-render-lead-bridge.php';
check(MSWPC_Render_Lead_Bridge::enqueue($id), 'enqueue failed');
$pending = MSWPC_Store::$state['render_lead_v1_' . $id];
check(($pending['source_created_at'] ?? null) === 120, 'source timestamp evidence missing');
check(($pending['source_origin'] ?? null) === 'https://mobilny-serwis-warszawa.pl', 'source origin evidence missing');
check(($pending['opt_in_start_at'] ?? null) === 100, 'opt-in fence evidence missing');
check(MSWPC_Render_Lead_Bridge::requires_retention($id, 120, 'https://mobilny-serwis-warszawa.pl'), 'pending must be retained');
check(MSWPC_Render_Lead_Bridge::requires_retention($id, 121, 'https://mobilny-serwis-warszawa.pl'), 'timestamp mismatch must retain fail-closed');
check(MSWPC_Render_Lead_Bridge::requires_retention($id, 120, 'https://other.invalid'), 'origin mismatch must retain fail-closed');
$state_before_preflight = MSWPC_Store::$state;
$lead_attempts_before_preflight = count($GLOBALS['sent']);
check(MSWPC_Render_Lead_Bridge::preflight()['state'] === 'preflight_verified',
    'matching preflight receipt was not verified');
check(MSWPC_Store::$state === $state_before_preflight, 'preflight mutated lead state');
check(count($GLOBALS['sent']) === $lead_attempts_before_preflight,
    'preflight created an outbound lead attempt');
check(count($GLOBALS['preflights']) === 1, 'preflight did not emit exactly one bounded request');
$GLOBALS['preflight_responses'] = ['mismatch', 503];
check(MSWPC_Render_Lead_Bridge::preflight()['state'] === 'preflight_unverified',
    'mismatched preflight receipt was accepted');
check(MSWPC_Render_Lead_Bridge::preflight()['state'] === 'preflight_unverified',
    'failed preflight did not fail closed');
check(MSWPC_Store::$state === $state_before_preflight, 'failed preflight mutated lead state');
check(count($GLOBALS['sent']) === $lead_attempts_before_preflight,
    'failed preflight dispatched a lead');
$state_before_manual_tick = MSWPC_Store::$state;
$lead_attempts_before_manual_tick = count($GLOBALS['sent']);
$heartbeats_before_manual_tick = count($GLOBALS['heartbeats']);
$preflights_before_manual_tick = count($GLOBALS['preflights']);
check(MSWPC_Render_Lead_Bridge::tick()['state'] === 'cron_context_unverified',
    'manual tick was accepted as host cron evidence');
check(MSWPC_Store::$state === $state_before_manual_tick,
    'manual tick mutated bridge state');
check(count($GLOBALS['sent']) === $lead_attempts_before_manual_tick,
    'manual tick dispatched a lead');
check(count($GLOBALS['heartbeats']) === $heartbeats_before_manual_tick,
    'manual tick emitted a signed heartbeat');
check(count($GLOBALS['preflights']) === $preflights_before_manual_tick,
    'manual tick emitted a signed preflight');
$GLOBALS['doing_cron'] = true;
$GLOBALS['current_filter'] = MSWPC_Core::CRON;

$GLOBALS['preflight_responses'] = [503];
$lead_attempts_before_preflight_failure = count($GLOBALS['sent']);
$heartbeats_before_preflight_failure = count($GLOBALS['heartbeats']);
check(MSWPC_Render_Lead_Bridge::tick()['state'] === 'preflight_unverified',
    'failed runtime preflight did not fail closed');
check(count($GLOBALS['sent']) === $lead_attempts_before_preflight_failure,
    'lead dispatch ran after unverified runtime preflight');
check(count($GLOBALS['heartbeats']) === $heartbeats_before_preflight_failure,
    'heartbeat ran after unverified runtime preflight');

$GLOBALS['heartbeat_responses'] = [503];
$lead_attempts_before_heartbeat_failure = count($GLOBALS['sent']);
check(MSWPC_Render_Lead_Bridge::tick()['state'] === 'cron_heartbeat_unverified',
    'failed heartbeat did not fail closed');
check(count($GLOBALS['sent']) === $lead_attempts_before_heartbeat_failure,
    'lead dispatch ran after unverified heartbeat');
check(count($GLOBALS['heartbeats']) === 1, 'existing tick did not emit exactly one heartbeat');
MSWPC_Store::$drop_next_key = 'render_lead_v1_' . $id;
check(MSWPC_Render_Lead_Bridge::tick()['state'] === 'retry_state_uncertain', 'lost retry state was reported as durable');
check(MSWPC_Render_Lead_Bridge::tick()['state'] === 'retry_same_event', '503 must stay pending');
check(MSWPC_Render_Lead_Bridge::tick()['state'] === 'idle', 'outage retry ignored backoff');
MSWPC_Store::$state['render_lead_v1_' . $id]['next_attempt_at'] = 0; // clock advanced
check(MSWPC_Render_Lead_Bridge::tick()['state'] === 'delivered_verified', 'matching readback required');
check(count($GLOBALS['sent']) === 3 && $GLOBALS['sent'][0] === $GLOBALS['sent'][1]
    && $GLOBALS['sent'][1] === $GLOBALS['sent'][2], 'retry changed body');
check(MSWPC_Render_Lead_Bridge::acknowledged($id), 'ack not stored');
$delivered = MSWPC_Store::$state['render_lead_v1_' . $id];
check(!isset($delivered['cipher']), 'PII copy survived verified ACK');
check(($delivered['source_created_at'] ?? null) === 120
    && ($delivered['source_origin'] ?? null) === 'https://mobilny-serwis-warszawa.pl'
    && ($delivered['opt_in_start_at'] ?? null) === 100, 'delivery dropped eligibility evidence');
check(!MSWPC_Render_Lead_Bridge::requires_retention($id, 120, 'https://mobilny-serwis-warszawa.pl'), 'acked row held');
check(MSWPC_Render_Lead_Bridge::requires_retention($id, 121, 'https://mobilny-serwis-warszawa.pl'), 'mismatched cleanup evidence accepted after ACK');
check(MSWPC_Render_Lead_Bridge::tick()['state'] === 'idle', 'duplicate send after ack');
$other = str_repeat('b', 24);
MSWPC_Leads38::$rows[$other] = array_replace(MSWPC_Leads38::$rows[$id], ['id'=>$other]);
check(MSWPC_Render_Lead_Bridge::enqueue($other), 'second enqueue failed');
$GLOBALS['responses'] = ['mismatch', 409];
check(MSWPC_Render_Lead_Bridge::tick()['state'] === 'retry_same_event', 'mismatched receipt was acked');
check(!MSWPC_Render_Lead_Bridge::acknowledged($other), 'mismatch became terminal');
MSWPC_Store::$state['render_lead_v1_' . $other]['next_attempt_at'] = 0; // clock advanced
check(MSWPC_Render_Lead_Bridge::tick()['state'] === 'held_conflict', 'conflict not held');
check(MSWPC_Render_Lead_Bridge::tick()['state'] === 'idle', 'conflict was resent');

// An eligible record older than the newest 50 must be revisited on a later tick.
$older = str_repeat('c', 24);
$older_row = array_replace(MSWPC_Leads38::$rows[$id], ['id'=>$older]);
MSWPC_Store::$state = [];
MSWPC_Leads38::$rows = [$older=>$older_row];
for ($n = 1; $n <= 55; $n++) {
    $newer = sprintf('%024x', $n);
    MSWPC_Leads38::$rows[$newer] = array_replace($older_row,
        ['id'=>$newer, 'created_at'=>99]); // outside the opt-in fence
}
$GLOBALS['responses'] = [200];
$GLOBALS['sent'] = [];
check(MSWPC_Render_Lead_Bridge::tick()['state'] === 'idle', 'first bounded scan should skip older record');
check(count($GLOBALS['sent']) === 0, 'old record sent from fixed recent window');
check(MSWPC_Render_Lead_Bridge::tick()['state'] === 'delivered_verified', 'older pending record was stranded');
check(count($GLOBALS['sent']) === 1, 'unexpected duplicate or newer record sent');
check(MSWPC_Render_Lead_Bridge::acknowledged($older), 'older record has no verified ACK');
check(count($GLOBALS['preflights']) > 1, 'existing cron ticks stopped verifying the managed sender');
check(count($GLOBALS['heartbeats']) > 1, 'existing cron ticks stopped emitting runtime proof');
echo "bridge test PASS\n";
