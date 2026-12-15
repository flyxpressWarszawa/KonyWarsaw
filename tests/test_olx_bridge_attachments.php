<?php
declare(strict_types=1);
define('ABSPATH', __DIR__);
$GLOBALS['msw_options'] = [];
$GLOBALS['msw_posts'] = [];
$GLOBALS['msw_messages'] = [];
function add_filter(...$args) {}
function wp_salt($scheme) { return 'isolated-test-salt-' . $scheme; }
function get_option($name, $default = false) { return $GLOBALS['msw_options'][$name] ?? $default; }
function update_option($name, $value, $autoload = null) { $GLOBALS['msw_options'][$name] = $value; return true; }
function wp_json_encode($value) { return json_encode($value, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES); }
function is_wp_error($value) { return $value instanceof WP_Error; }
function sanitize_key($value) { return strtolower(preg_replace('/[^a-z0-9_\-]/i', '', $value)); }
function wp_remote_retrieve_response_code($response) { return $response['code']; }
function wp_remote_retrieve_body($response) { return $response['body']; }
function wp_remote_post($url, $args) {
    $payload = json_decode($args['body'], true);
    $GLOBALS['msw_posts'][] = ['url' => $url, 'payload' => $payload];
    return ['code' => 200, 'body' => str_ends_with($url, '/events')
        ? '{"saved":true,"mapped":true}' : '{"items":[]}'];
}
class WP_Error {
    private $code;
    public function __construct($code, $message = '', $data = null) { $this->code = $code; }
    public function get_error_code() { return $this->code; }
}
class MSW_OLX_Direct {
    public static function allowed() { return true; }
    public static function chat_threads($offset, $limit) {
        return ['items' => [['uuid' => 'thread-1', 'interlocutor_id' => '22', 'advert_id' => '33']], 'next_offset' => 0];
    }
    public static function chat_messages($thread, $offset, $limit) {
        return ['account_id' => '11', 'snapshot_count' => count($GLOBALS['msw_messages']),
            'items' => $GLOBALS['msw_messages'], 'thread' => ['interlocutor_id' => '22', 'advert_id' => '33']];
    }
}
require __DIR__ . '/../wordpress/mu-plugins/msw-olx-bridge.php';
$method = new ReflectionMethod(MSW_OLX_Bridge::class, 'encrypt');
$method->setAccessible(true);
$secret = $method->invoke(null, str_repeat('s', 40));
$token = $method->invoke(null, str_repeat('t', 40));
if (is_wp_error($secret) || is_wp_error($token)) { throw new RuntimeException('Crypto unavailable'); }
update_option(MSW_OLX_Bridge::OPTION, wp_json_encode(['secret' => $secret, 'token' => $token]));
function assert_same($actual, $expected, $name) {
    if ($actual !== $expected) {
        throw new RuntimeException($name . ' expected ' . var_export($expected, true) . ' got ' . var_export($actual, true));
    }
}
function run_case($messages) {
    $GLOBALS['msw_messages'] = $messages;
    $GLOBALS['msw_posts'] = [];
    return MSW_OLX_Bridge::sync(['thread_limit' => 1, 'thread_offset' => 0, 'inbound_only' => true]);
}
$attachments = [];
for ($i = 1; $i <= 4; $i++) {
    $attachments[] = ['type' => 'received', 'uuid' => 'msg-' . $i, 'text' => '',
        'attachments' => [['type' => 'image']]];
}
$result = run_case(array_merge($attachments, [['type' => 'received', 'uuid' => 'msg-5', 'text' => '0']]));
assert_same($result['attachment_only_messages'], 4, 'attachment count');
assert_same($result['manual_review_threads'], 1, 'review thread count');
assert_same($result['errors'], 0, 'attachment is not malformed');
assert_same($result['events_saved'], 1, '0 text is valid');
assert_same($result['ok'], false, 'unsynced attachment cannot be verified');
assert_same(MSW_OLX_Bridge::status()['last_result'], 'review_required', 'review state');
assert_same(count($GLOBALS['msw_posts']), 1, 'no fabricated event for attachment');
assert_same(MSW_OLX_Bridge::verify_sync($result)['verified'], false, 'verification gate');

$result = run_case([['type' => 'received', 'uuid' => 'msg-6', 'text' => 'Dzień dobry']]);
assert_same($result['ok'], true, 'normal text succeeds');
assert_same($result['events_saved'], 1, 'normal event saved');
assert_same(MSW_OLX_Bridge::status()['last_result'], 'ok', 'healthy state');

$result = run_case([['type' => 'received', 'uuid' => 'msg-7', 'text' => '', 'attachments' => []]]);
assert_same($result['errors'], 1, 'empty no attachment is error');
assert_same($result['error_codes']['message_empty_text'], 1, 'precise error code');
assert_same(count($GLOBALS['msw_posts']), 0, 'no invalid event sent');

$result = run_case([['type' => 'received', 'text' => 'bez identyfikatora']]);
assert_same($result['errors'], 1, 'missing ID is error');
assert_same($result['error_codes']['message_missing_id'], 1, 'precise missing ID code');
assert_same(count($GLOBALS['msw_posts']), 0, 'no invented ID');
echo "4 integration scenarios PASS\n";
