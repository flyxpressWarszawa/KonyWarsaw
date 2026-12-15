<?php
/**
 * Plugin Name: MSW OLX Bridge
 * Description: Private signed OLX inbox sync to the MSW contractor base.
 * Version: 1.0.4
 */
if (!defined('ABSPATH')) { exit; }

final class MSW_OLX_Bridge {
    const OPTION = 'msw_olx_bridge_credentials';
    const STATE = 'msw_olx_bridge_sync_state';
    const BASE = 'https://msw-baza-wykonawcow.mobilny-serwis.chatgpt.site';
    const MAX_THREADS = 50;
    const MAX_MESSAGES = 20;

    public static function boot() {
        add_filter('mswdc_tool_definitions', array(__CLASS__, 'definitions'), 20, 1);
        add_filter('mswdc_tool_dispatch', array(__CLASS__, 'dispatch'), 20, 3);
    }

    private static function crypto_key() {
        return hash_hkdf('sha256', wp_salt('auth') . wp_salt('secure_auth'), 32,
            'MSW OLX Bridge credentials v1', 'msw-olx-bridge');
    }

    private static function encrypt($plain) {
        try {
            $key = self::crypto_key();
            if (function_exists('sodium_crypto_secretbox')) {
                $nonce = random_bytes(SODIUM_CRYPTO_SECRETBOX_NONCEBYTES);
                return 's1:' . base64_encode($nonce . sodium_crypto_secretbox($plain, $nonce, $key));
            }
            if (function_exists('openssl_encrypt') && in_array('aes-256-gcm', openssl_get_cipher_methods(), true)) {
                $iv = random_bytes(12); $tag = '';
                $cipher = openssl_encrypt($plain, 'aes-256-gcm', $key, OPENSSL_RAW_DATA, $iv, $tag, 'msw-olx-bridge', 16);
                if ($cipher !== false) { return 'g1:' . base64_encode($iv . $tag . $cipher); }
            }
        } catch (Throwable $e) {}
        return new WP_Error('msw_olx_bridge_crypto', 'Nie udało się zaszyfrować poświadczeń mostka.');
    }

    private static function decrypt($value) {
        if (!is_string($value) || strlen($value) < 8) { return new WP_Error('msw_olx_bridge_crypto', 'Brak poświadczeń mostka.'); }
        try {
            $type = substr($value, 0, 3); $raw = base64_decode(substr($value, 3), true); $key = self::crypto_key(); $plain = false;
            if ($raw !== false && $type === 's1:' && function_exists('sodium_crypto_secretbox_open') && strlen($raw) > 40) {
                $plain = sodium_crypto_secretbox_open(substr($raw, 24), substr($raw, 0, 24), $key);
            } elseif ($raw !== false && $type === 'g1:' && function_exists('openssl_decrypt') && strlen($raw) > 28) {
                $plain = openssl_decrypt(substr($raw, 28), 'aes-256-gcm', $key, OPENSSL_RAW_DATA,
                    substr($raw, 0, 12), substr($raw, 12, 16), 'msw-olx-bridge');
            }
            if (is_string($plain)) { return $plain; }
        } catch (Throwable $e) {}
        return new WP_Error('msw_olx_bridge_crypto', 'Nie można odszyfrować poświadczeń mostka.');
    }

    private static function credential($field) {
        $raw = get_option(self::OPTION, '');
        $record = is_string($raw) ? json_decode($raw, true) : null;
        return is_array($record) && isset($record[$field]) ? self::decrypt($record[$field])
            : new WP_Error('msw_olx_bridge_unconfigured', 'Mostek OLX nie jest skonfigurowany.');
    }

    private static function configure($args) {
        if (!class_exists('MSW_OLX_Direct') || !MSW_OLX_Direct::allowed()) {
            return new WP_Error('msw_olx_bridge_forbidden', 'Wymagane uprawnienia administratora.', array('status' => 403));
        }
        $secret = isset($args['shared_secret']) && is_string($args['shared_secret']) ? $args['shared_secret'] : '';
        $token = isset($args['site_bypass_token']) && is_string($args['site_bypass_token']) ? $args['site_bypass_token'] : '';
        if (strlen($secret) < 32 || strlen($secret) > 128 || !preg_match('/^[A-Za-z0-9_-]+$/D', $secret)
            || strlen($token) < 20 || strlen($token) > 512) {
            return new WP_Error('msw_olx_bridge_input', 'Brak poprawnego sekretu HMAC albo tokenu dostępu do prywatnej Bazy.');
        }
        $secretCipher = self::encrypt($secret); $tokenCipher = self::encrypt($token);
        if (is_wp_error($secretCipher) || is_wp_error($tokenCipher)) {
            return new WP_Error('msw_olx_bridge_crypto', 'Nie udało się zaszyfrować poświadczeń.');
        }
        $record = wp_json_encode(array('secret' => $secretCipher, 'token' => $tokenCipher, 'configured_at' => gmdate('c')));
        update_option(self::OPTION, $record, false);
        $saved = get_option(self::OPTION, ''); $check = is_string($saved) ? json_decode($saved, true) : null;
        $storedSecret = is_array($check) && isset($check['secret']) ? self::decrypt($check['secret']) : new WP_Error('save', 'Brak zapisu.');
        $storedToken = is_array($check) && isset($check['token']) ? self::decrypt($check['token']) : new WP_Error('save', 'Brak zapisu.');
        $ok = !is_wp_error($storedSecret) && !is_wp_error($storedToken)
            && hash_equals($secret, $storedSecret) && hash_equals($token, $storedToken);
        unset($secret, $token, $storedSecret, $storedToken);
        if (!$ok) { return new WP_Error('msw_olx_bridge_save', 'Nie potwierdzono trwałego zapisu poświadczeń.'); }
        return array('configured' => true, 'credential_persisted' => true, 'secret_exposed' => false);
    }

    private static function secret() { return self::credential('secret'); }
    private static function gateway() { return self::credential('token'); }

    public static function status() {
        $secret = self::secret(); $token = self::gateway(); $state = get_option(self::STATE, array());
        $configured = !is_wp_error($secret) && !is_wp_error($token);
        unset($secret, $token);
        $state = is_array($state) ? $state : array();
        $codes = is_array($state['error_codes'] ?? null) ? $state['error_codes'] : array();
        $safeCodes = array();
        foreach (array('thread_identity_incomplete', 'message_missing_id_or_text', 'message_missing_id', 'message_invalid_text', 'message_empty_text', 'outbox_claim_failed', 'outbox_claim_invalid', 'outbox_ack_unconfirmed') as $code) {
            if (isset($codes[$code])) { $safeCodes[$code] = max(0, (int) $codes[$code]); }
        }
        return array('error_categories' => $safeCodes, 'configured' => $configured, 'last_run_at' => $state['last_run_at'] ?? null,
            'last_result' => $state['last_result'] ?? 'not_run', 'events_saved' => (int) ($state['events_saved'] ?? 0),
            'replies_confirmed' => (int) ($state['replies_confirmed'] ?? 0),
            'replies_uncertain' => isset($state['replies_uncertain']) && is_int($state['replies_uncertain']) && $state['replies_uncertain'] >= 0 ? $state['replies_uncertain'] : null, 'errors' => (int) ($state['errors'] ?? 0),
            'thread_offset' => (int) ($state['thread_offset'] ?? 0),
            'attachment_only_messages' => (int) ($state['attachment_only_messages'] ?? 0),
            'manual_review_threads' => (int) ($state['manual_review_threads'] ?? 0), 'secret_exposed' => false);
    }

    public static function probe() {
        $secret = self::secret(); $token = self::gateway();
        if (is_wp_error($secret) || is_wp_error($token)) { return new WP_Error('msw_olx_bridge_unconfigured', 'Mostek nie jest skonfigurowany.'); }
        $fingerprint = hash('sha256', $secret); unset($secret);
        $url = self::BASE . '/api/crm/bridge/v1/keycheck?fingerprint=' . rawurlencode($fingerprint);
        $response = wp_remote_get($url, array('timeout' => 15, 'redirection' => 0, 'sslverify' => true,
            'reject_unsafe_urls' => true, 'limit_response_size' => 8192,
            'headers' => array('Accept' => 'application/json', 'OAI-Sites-Authorization' => 'Bearer ' . $token)));
        unset($token);
        if (is_wp_error($response)) { return array('gateway_reachable' => false, 'environment_matches' => false, 'http_status' => 0); }
        $status = (int) wp_remote_retrieve_response_code($response);
        $body = json_decode(wp_remote_retrieve_body($response), true);
        return array('gateway_reachable' => $status === 200, 'environment_matches' => $status === 200 && is_array($body) && !empty($body['matches']),
            'remote_configured' => $status === 200 && is_array($body) && !empty($body['configured']), 'http_status' => $status, 'secret_exposed' => false);
    }

    private static function post($relative, $payload, $secret, $token) {
        if (!preg_match('#^[A-Za-z0-9_/-]{1,256}$#D', $relative) || strpos($relative, '..') !== false) {
            return new WP_Error('msw_olx_bridge_path', 'Nieprawidłowa trasa mostka.');
        }
        try {
            $raw = wp_json_encode($payload);
            $timestamp = (string) time();
            $nonce = rtrim(strtr(base64_encode(random_bytes(18)), '+/', '-_'), '=');
            $path = '/api/crm/bridge/v1/' . $relative;
            $canonical = implode(chr(10), array($timestamp, $nonce, 'POST', '/' . $relative, $raw));
            $signature = hash_hmac('sha256', $canonical, $secret);
            $response = wp_remote_post(self::BASE . $path, array(
                'timeout' => 25, 'redirection' => 0, 'sslverify' => true, 'reject_unsafe_urls' => true,
                'limit_response_size' => 262144,
                'headers' => array('Content-Type' => 'application/json', 'Accept' => 'application/json',
                    'OAI-Sites-Authorization' => 'Bearer ' . $token, 'X-MSW-Timestamp' => $timestamp,
                    'X-MSW-Nonce' => $nonce, 'X-MSW-Signature' => $signature),
                'body' => $raw, 'data_format' => 'body'));
        } catch (Throwable $e) { return new WP_Error('msw_olx_bridge_transport', 'Baza nie odpowiedziała.'); }
        if (is_wp_error($response)) { return new WP_Error('msw_olx_bridge_transport', 'Baza nie odpowiedziała.'); }
        $status = (int) wp_remote_retrieve_response_code($response);
        $body = json_decode(wp_remote_retrieve_body($response), true);
        if ($status < 200 || $status >= 300 || !is_array($body)) {
            return new WP_Error('msw_olx_bridge_http', 'Baza nie potwierdziła operacji.', array('status' => $status, 'provider_error' => is_array($body) ? sanitize_text_field($body['error'] ?? '') : ''));
        }
        return $body;
    }

    public static function sync($args = array()) {
        if (!class_exists('MSW_OLX_Direct') || !MSW_OLX_Direct::allowed()) {
            return new WP_Error('msw_olx_bridge_forbidden', 'Wymagane uprawnienia administratora.', array('status' => 403));
        }
        $secret = self::secret(); $token = self::gateway();
        if (is_wp_error($secret) || is_wp_error($token)) { return new WP_Error('msw_olx_bridge_unconfigured', 'Mostek nie jest skonfigurowany.'); }
        $state = get_option(self::STATE, array()); $state = is_array($state) ? $state : array();
        $offset = isset($args['thread_offset']) ? max(0, min(100000, (int) $args['thread_offset'])) : max(0, (int) ($state['thread_offset'] ?? 0));
        $inboundOnly = !empty($args['inbound_only']);
        $limit = isset($args['thread_limit']) ? max(1, min($inboundOnly ? 3 : self::MAX_THREADS, (int) $args['thread_limit'])) : ($inboundOnly ? 2 : 10);
        $threads = MSW_OLX_Direct::chat_threads($offset, $limit);
        if (is_wp_error($threads)) { unset($secret, $token); return $threads; }
        $nextOffset = !empty($threads['next_offset']) ? (int) $threads['next_offset'] : 0;
        $saved = 0; $unmatched = 0; $errors = 0; $threadCount = 0; $errorCodes = array(); $errorMessages = array();
        $attachmentOnly = 0; $reviewThreads = array();
        foreach ((isset($threads['items']) && is_array($threads['items']) ? $threads['items'] : array()) as $thread) {
            if (!is_array($thread)) { continue; }
            $threadId = isset($thread['uuid']) ? (string) $thread['uuid'] : (string) ($thread['id'] ?? '');
            if ($threadId === '' || empty($thread['interlocutor_id']) || empty($thread['advert_id'])) { $errors++; $errorCodes['thread_identity_incomplete'] = ($errorCodes['thread_identity_incomplete'] ?? 0) + 1; continue; }
            $threadCount++;
            $messages = MSW_OLX_Direct::chat_messages($threadId, 0, self::MAX_MESSAGES);
            if (is_wp_error($messages)) { $errors++; $k = sanitize_key($messages->get_error_code()); $errorCodes[$k] = ($errorCodes[$k] ?? 0) + 1; continue; }
            $snapshot = (int) ($messages['snapshot_count'] ?? 0);
            if ($snapshot > self::MAX_MESSAGES) {
                $messages = MSW_OLX_Direct::chat_messages($threadId, max(0, $snapshot - self::MAX_MESSAGES), self::MAX_MESSAGES);
                if (is_wp_error($messages)) { $errors++; $k = sanitize_key($messages->get_error_code()); $errorCodes[$k] = ($errorCodes[$k] ?? 0) + 1; continue; }
            }
            $accountId = (string) ($messages['account_id'] ?? '');
            $threadView = is_array($messages['thread'] ?? null) ? $messages['thread'] : $thread;
            $threadView['id'] = $threadId; $threadView['uuid'] = $threadId;
            if (isset($threadView['interlocutor_id'])) { $threadView['interlocutor_id'] = (string) $threadView['interlocutor_id']; }
            if (isset($threadView['advert_id'])) { $threadView['advert_id'] = (string) $threadView['advert_id']; }
            foreach ((isset($messages['items']) && is_array($messages['items']) ? $messages['items'] : array()) as $message) {
                if (!is_array($message) || ($message['type'] ?? '') !== 'received') { continue; }
                $messageId = isset($message['uuid']) ? (string) $message['uuid'] : (string) ($message['id'] ?? '');
                if ($messageId === '') { $errors++; $errorCodes['message_missing_id'] = ($errorCodes['message_missing_id'] ?? 0) + 1; continue; }
                if (!isset($message['text']) || !is_string($message['text'])) {
                    $errors++; $errorCodes['message_invalid_text'] = ($errorCodes['message_invalid_text'] ?? 0) + 1; continue;
                }
                // OLX accepts image/file messages with an empty text field. The
                // provider ID is valid, but the CRM text-event contract cannot
                // represent the attachment. Never invent a customer message.
                if (trim($message['text']) === '') {
                    if (isset($message['attachments']) && is_array($message['attachments']) && count($message['attachments']) > 0) {
                        $attachmentOnly++;
                        $reviewThreads[$threadId] = true;
                    } else {
                        $errors++;
                        $errorCodes['message_empty_text'] = ($errorCodes['message_empty_text'] ?? 0) + 1;
                    }
                    continue;
                }
                $message['id'] = $messageId; $message['uuid'] = $messageId;
                $result = self::post('events', array('source' => 'olx_direct', 'account_id' => $accountId,
                    'thread_id' => $threadId, 'message_id' => $messageId, 'thread' => $threadView, 'message' => $message), $secret, $token);
                if (is_wp_error($result) || empty($result['saved'])) {
                    $errors++; $k = is_wp_error($result) ? sanitize_key($result->get_error_code()) : 'bridge_unconfirmed';
                    if (is_wp_error($result) && is_array($result->get_error_data())) { $data = $result->get_error_data(); $k .= '_' . (int) ($data['status'] ?? 0); if (!empty($data['provider_error'])) { $errorMessages[] = (string) $data['provider_error']; } }
                    $errorCodes[$k] = ($errorCodes[$k] ?? 0) + 1; continue;
                }
                $saved++; if (empty($result['mapped'])) { $unmatched++; }
            }
        }
        $confirmed = 0; $uncertain = 0;
        if (!$inboundOnly) {
        $claim = self::post('outbox/claim', array('worker_id' => 'msw-olx-bridge-v1', 'limit' => 5), $secret, $token);
        if (is_wp_error($claim)) { $errors++; $errorCodes['outbox_claim_failed'] = ($errorCodes['outbox_claim_failed'] ?? 0) + 1; $claim = array('items' => array()); }
        foreach ((isset($claim['items']) && is_array($claim['items']) ? $claim['items'] : array()) as $item) {
            if (!is_array($item) || empty($item['id']) || empty($item['claim_token'])) { $errors++; $errorCodes['outbox_claim_invalid'] = ($errorCodes['outbox_claim_invalid'] ?? 0) + 1; continue; }
            $reply = MSW_OLX_Direct::chat_reply(array('request_id' => (string) $item['request_id'],
                'thread_id' => (string) $item['thread_id'], 'expected_account_id' => (string) $item['expected_account_id'],
                'expected_interlocutor_id' => (string) $item['expected_interlocutor_id'],
                'expected_advert_id' => (string) $item['expected_advert_id'], 'text' => (string) $item['text']));
            $verify = MSW_OLX_Direct::verify_reply($reply);
            $verified = !empty($verify['verified']); $status = $verified ? 'sent' : 'uncertain';
            if (!$verified) { $uncertain++; }
            $messageId = is_array($reply) && isset($reply['message_id']) ? (string) $reply['message_id'] : '';
            $ack = self::post('outbox/' . rawurlencode((string) $item['id']) . '/ack',
                array('request_id' => (string) $item['request_id'], 'claim_token' => (string) $item['claim_token'],
                    'status' => $status, 'verified' => $verified, 'message_id' => $messageId), $secret, $token);
            if (is_wp_error($ack) || empty($ack['acknowledged'])) { $errors++; $errorCodes['outbox_ack_unconfirmed'] = ($errorCodes['outbox_ack_unconfirmed'] ?? 0) + 1; }
            elseif ($verified) { $confirmed++; }
        }
        }
        $result = array('ok' => $errors === 0 && $attachmentOnly === 0, 'threads_seen' => $threadCount, 'events_saved' => $saved,
            'unmatched_messages' => $unmatched, 'replies_confirmed' => $confirmed, 'replies_uncertain' => $uncertain,
            'errors' => $errors, 'error_codes' => $errorCodes, 'error_messages' => array_values(array_unique($errorMessages)),
            'attachment_only_messages' => $attachmentOnly, 'manual_review_threads' => count($reviewThreads),
            'inbound_only' => $inboundOnly, 'thread_offset' => $nextOffset, 'verified_at' => gmdate('c'));
        update_option(self::STATE, array('last_run_at' => $result['verified_at'], 'last_result' => $errors > 0 ? 'partial' : ($attachmentOnly > 0 ? 'review_required' : 'ok'),
            'events_saved' => $saved, 'replies_confirmed' => $confirmed, 'replies_uncertain' => $uncertain,
            'errors' => $errors, 'error_codes' => $errorCodes, 'thread_offset' => $nextOffset,
            'attachment_only_messages' => $attachmentOnly, 'manual_review_threads' => count($reviewThreads)), false);
        unset($secret, $token);
        return $result;
    }

    public static function verify_sync($result) {
        $ok = is_array($result) && !empty($result['ok']) && isset($result['threads_seen'], $result['events_saved'], $result['errors'], $result['replies_uncertain'])
            && $result['errors'] === 0 && $result['replies_uncertain'] === 0;
        return array('verified' => $ok, 'evidence' => $ok
            ? 'Baza potwierdziła zapis/odczyt tego przebiegu; zero błędów i brak ponawiania odpowiedzi niepewnych.'
            : 'Przebieg niezweryfikowany. Sprawdź kody błędów i wiadomości z samymi załącznikami; nie ponawiaj odpowiedzi o niepewnym wyniku.');
    }

    public static function definitions($tools) {
        if (!is_array($tools)) { return $tools; }
        $empty = array('type' => 'object', 'properties' => new stdClass(), 'additionalProperties' => false);
        $tools['olx-bridge-status'] = array('name' => 'Status mostka OLX do Bazy',
            'description' => 'Odczytuje stan integracji bez ujawniania sekretu.', 'schema' => $empty, 'readonly' => true);
        $tools['olx-bridge-configure'] = array('name' => 'Skonfiguruj mostek OLX do Bazy',
            'description' => 'Zapisuje zaszyfrowany sekret HMAC i token dostępu do prywatnej Bazy; odpowiedź nie zawiera poświadczeń.',
            'schema' => array('type' => 'object', 'additionalProperties' => false, 'required' => array('shared_secret', 'site_bypass_token'),
                'properties' => array('shared_secret' => array('type' => 'string', 'minLength' => 32, 'maxLength' => 128, 'pattern' => '^[A-Za-z0-9_-]+$'),
                    'site_bypass_token' => array('type' => 'string', 'minLength' => 20, 'maxLength' => 512))),
            'readonly' => false);
        $tools['olx-bridge-probe'] = array('name' => 'Sprawdź podpis i dostęp mostka OLX',
            'description' => 'Weryfikuje dostęp do prywatnej Bazy i zgodność odcisku klucza; nie odczytuje ani nie zmienia wiadomości.',
            'schema' => $empty, 'readonly' => true);
        $tools['olx-bridge-sync'] = array('name' => 'Synchronizuj OLX z Bazą',
            'description' => 'Pobiera przychodzące wiadomości z ograniczonej strony rozmów i obsługuje wyłącznie zatwierdzone odpowiedzi z kolejki. Nie ponawia wyniku niepewnego.',
            'schema' => array('type' => 'object', 'additionalProperties' => false, 'properties' => array(
                'thread_limit' => array('type' => 'integer', 'minimum' => 1, 'maximum' => 50, 'default' => 10),
                'thread_offset' => array('type' => 'integer', 'minimum' => 0, 'maximum' => 100000)),),
            'readonly' => false, 'verify_callback' => array(__CLASS__, 'verify_sync'));
        $tools['olx-bridge-inbox-sync'] = array('name' => 'Synchronizuj tylko przychodzące wiadomości OLX',
            'description' => 'Najwyżej trzy wątki, bez pobierania kolejki odpowiedzi i bez wysyłania.',
            'schema' => array('type' => 'object', 'additionalProperties' => false, 'properties' => array(
                'thread_limit' => array('type' => 'integer', 'minimum' => 1, 'maximum' => 3),
                'thread_offset' => array('type' => 'integer', 'minimum' => 0, 'maximum' => 100000))),
            'readonly' => false, 'verify_callback' => array(__CLASS__, 'verify_sync'));
        return $tools;
    }

    public static function dispatch($result, $operation, $arguments) {
        $known = array('olx-bridge-status', 'olx-bridge-configure', 'olx-bridge-probe', 'olx-bridge-sync', 'olx-bridge-inbox-sync');
        if ($result !== null || !in_array($operation, $known, true)) { return $result; }
        if (!class_exists('MSW_OLX_Direct') || !MSW_OLX_Direct::allowed()) {
            return new WP_Error('msw_olx_bridge_forbidden', 'Wymagane uprawnienia administratora.', array('status' => 403));
        }
        $arguments = is_array($arguments) ? $arguments : array();
        if ($operation === 'olx-bridge-status') { return self::status(); }
        if ($operation === 'olx-bridge-configure') { return self::configure($arguments); }
        if ($operation === 'olx-bridge-probe') { return self::probe(); }
        if ($operation === 'olx-bridge-inbox-sync') { $arguments['inbound_only'] = true; }
        return self::sync($arguments);
    }
}
MSW_OLX_Bridge::boot();
