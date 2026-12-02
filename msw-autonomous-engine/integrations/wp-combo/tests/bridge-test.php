<?php
define('ABSPATH', __DIR__);
define('MSWPC_RENDER_LEAD_ENABLED', true);
define('MSWPC_RENDER_LEAD_START_AT', 100);
define('MSWPC_RENDER_LEAD_SECRET', str_repeat('s', 40));
define('MSWPC_RENDER_LEAD_ENDPOINT', 'https://msw-lead-pilot.onrender.com/v1/leads');

function home_url($path) { return 'https://wideodom.eu/'; }
function untrailingslashit($value) { return rtrim($value, '/'); }
function wp_parse_url($value, $part = -1) { return parse_url($value, $part); }
function wp_json_encode($value, $flags = 0) { return json_encode($value, $flags | JSON_THROW_ON_ERROR); }
function is_wp_error($value) { return false; }
function wp_remote_retrieve_response_code($value) { return $value['code']; }
function wp_remote_retrieve_body($value) { return $value['body']; }
function check($value, $message) { if (!$value) throw new RuntimeException($message); }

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
    'source'=>'https://wideodom.eu','created_at'=>120,'state'=>'satellite_pending'];
$GLOBALS['responses'] = [503, 503, 200];
$GLOBALS['sent'] = [];
function wp_safe_remote_post($url, $options) {
    check($url === MSWPC_RENDER_LEAD_ENDPOINT, 'unexpected endpoint');
    $GLOBALS['sent'][] = $options['body'];
    $status = array_shift($GLOBALS['responses']);
    $event = json_decode($options['body'], true);
    $sig = 'v1=' . hash_hmac('sha256', $options['headers']['X-MSW-Timestamp'] . '.' . $options['body'], MSWPC_RENDER_LEAD_SECRET);
    check(hash_equals($sig, $options['headers']['X-MSW-Signature']), 'bad request signature');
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
check(($pending['source_origin'] ?? null) === 'https://wideodom.eu', 'source origin evidence missing');
check(($pending['opt_in_start_at'] ?? null) === 100, 'opt-in fence evidence missing');
check(MSWPC_Render_Lead_Bridge::requires_retention($id, 120, 'https://wideodom.eu'), 'pending must be retained');
check(MSWPC_Render_Lead_Bridge::requires_retention($id, 121, 'https://wideodom.eu'), 'timestamp mismatch must retain fail-closed');
check(MSWPC_Render_Lead_Bridge::requires_retention($id, 120, 'https://other.invalid'), 'origin mismatch must retain fail-closed');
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
    && ($delivered['source_origin'] ?? null) === 'https://wideodom.eu'
    && ($delivered['opt_in_start_at'] ?? null) === 100, 'delivery dropped eligibility evidence');
check(!MSWPC_Render_Lead_Bridge::requires_retention($id, 120, 'https://wideodom.eu'), 'acked row held');
check(MSWPC_Render_Lead_Bridge::requires_retention($id, 121, 'https://wideodom.eu'), 'mismatched cleanup evidence accepted after ACK');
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
echo "bridge test PASS\n";
