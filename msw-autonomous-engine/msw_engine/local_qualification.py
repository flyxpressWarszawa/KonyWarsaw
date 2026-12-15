"""One-shot, local-only qualification of the existing MSW federation bridge.
No production activation, policy change, paid fallback, or Qwen replay.
Run inside the existing authorized worker only; default is offline self-test.
"""
import argparse
import hashlib
import json
import os
import re
import stat
import tempfile
import time
from pathlib import Path

QUERY = 'Synthetic test: check the technical quality of an electrical socket service.'
PREFIX = 'Suggest one technical quality check for this public MSW service metadata: '
MODEL = 'SmolLM2-135M-Instruct-Q4_K_M'
WEIGHT = '2e8040ceae7815abe0dcb3540b9995eaa1fa0d2ca9e797d0a635ae4433c68c2d'
RUNTIME = 'llama.cpp-b11979-local-cpu'
REQUEST = 'fed-owned-' + hashlib.sha256((PREFIX + QUERY[:450]).encode()).hexdigest()[:40]
SCHEMA = 'msw.private-ai.owned-probe.v1'


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def classify(response):
    if not isinstance(response, dict):
        return {'state': 'outcome_unknown', 'reason': 'response_type'}
    state = response.get('state')
    if state == 'suppressed_by_primary_openai_policy' and response.get('generation_requested') is False:
        return {'state': 'policy_suppressed', 'reason': 'do_not_resample'}
    if state == 'not_enabled':
        return {'state': 'not_enabled', 'reason': 'existing_owner_grant_required'}
    if state != 'native_contract_verified':
        return {'state': 'outcome_unknown', 'reason': 'no_verified_native_contract'}
    text, tokens = response.get('text'), response.get('tokens_generated')
    if not (response.get('request_id') == REQUEST and response.get('model') == MODEL
            and response.get('weight_sha256') == WEIGHT and response.get('runtime') == RUNTIME
            and type(tokens) is int and 1 <= tokens <= 64
            and isinstance(text, str) and 0 < len(text.encode()) <= 4096 and text.strip()):
        return {'state': 'contract_rejected', 'reason': 'identity_or_output'}
    return {'state': 'owned_advice_contract_verified', 'model': MODEL, 'weight_sha256': WEIGHT,
            'runtime': RUNTIME, 'tokens_generated': tokens, 'answer_sha256': digest(text),
            'quality_verified': False, 'native_consumer_ack': False}


def qwen_gate(report):
    """Never infer Qwen availability from a selected route or old successful calls."""
    if not isinstance(report, dict) or not isinstance(report.get('routes'), list):
        return {'state': 'blocked', 'reason': 'route_report_missing'}
    rows = [r for r in report['routes'] if isinstance(r, dict) and r.get('id') == 'local-qwen3-0.6b']
    if len(rows) != 1:
        return {'state': 'blocked', 'reason': 'route_identity'}
    row = rows[0]
    if row.get('reason') == 'OUTCOME_UNKNOWN' or row.get('status') != 'READY':
        return {'state': 'blocked', 'reason': 'fresh_isolated_probe_required', 'replay_allowed': False}
    return {'state': 'fresh_receipt_required', 'reason': 'status_alone_is_not_inference', 'replay_allowed': False}


def run_owned(directory, gateway):
    # The caller supplies the existing private worker data directory; no arbitrary endpoint.
    root = Path(directory)
    if not root.is_dir() or root.is_symlink():
        raise ValueError('private_data_directory_required')
    mode = root.stat()
    if mode.st_uid != os.geteuid() or mode.st_mode & 0o022:
        raise ValueError('unsafe_data_directory')
    journal = root / 'private-ai-qualification'
    journal.mkdir(mode=0o700, exist_ok=True)
    mode = journal.lstat()
    if not stat.S_ISDIR(mode.st_mode) or mode.st_uid != os.geteuid() or mode.st_mode & 0o077:
        raise ValueError('unsafe_journal_directory')
    path = journal / 'owned-advice-v1.json'
    base = {'schema': SCHEMA, 'request_id': REQUEST, 'query_sha256': digest(QUERY),
            'started_at': int(time.time()), 'paid_fallback_allowed': False, 'production_changed': False}
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        return {'state': 'already_attempted', 'replay_allowed': False}
    # Write-ahead intent persists before transmission. Crash/timeout never permits automatic retry.
    with os.fdopen(fd, 'w') as f:
        json.dump({**base, 'state': 'attempt_started'}, f); f.flush(); os.fsync(f.fileno())
    dfd = os.open(journal, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try: os.fsync(dfd)
    finally: os.close(dfd)
    try:
        verdict = classify(gateway('owned_advice', {'query': QUERY}))
    except Exception:
        verdict = {'state': 'outcome_unknown', 'reason': 'transport_or_contract_error'}
    result = {**base, **verdict, 'completed_at': int(time.time()), 'replay_allowed': False}
    with tempfile.NamedTemporaryFile(mode='w', dir=journal, delete=False) as f:
        json.dump(result, f); f.flush(); os.fsync(f.fileno()); temp = f.name
    os.replace(temp, path)
    dfd = os.open(journal, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try: os.fsync(dfd)
    finally: os.close(dfd)
    if json.loads(path.read_text()) != result:
        raise ValueError('journal_readback_mismatch')
    return result


def self_test():
    good = {'state': 'native_contract_verified', 'request_id': REQUEST, 'model': MODEL,
            'weight_sha256': WEIGHT, 'runtime': RUNTIME, 'text': 'Check socket condition.', 'tokens_generated': 6}
    assert classify(good)['state'] == 'owned_advice_contract_verified'
    assert classify({**good, 'request_id': 'wrong'})['state'] == 'contract_rejected'
    assert classify({**good, 'model': 'qwen'})['state'] == 'contract_rejected'
    assert classify({**good, 'weight_sha256': 'wrong'})['state'] == 'contract_rejected'
    assert classify({**good, 'runtime': 'wrong'})['state'] == 'contract_rejected'
    assert classify({**good, 'tokens_generated': True})['state'] == 'contract_rejected'
    assert classify({**good, 'text': ''})['state'] == 'contract_rejected'
    assert classify({'state': 'suppressed_by_primary_openai_policy', 'generation_requested': False})['state'] == 'policy_suppressed'
    assert classify({'state': 'not_enabled'})['state'] == 'not_enabled'
    assert classify({'state': 'unavailable'})['state'] == 'outcome_unknown'
    assert qwen_gate({'routes': [{'id': 'local-qwen3-0.6b', 'status': 'COOLDOWN', 'reason': 'OUTCOME_UNKNOWN'}]})['state'] == 'blocked'
    assert qwen_gate({'routes': [{'id': 'local-qwen3-0.6b', 'status': 'READY'}]})['state'] == 'fresh_receipt_required'
    with tempfile.TemporaryDirectory() as d:
        calls = []
        def fake(op, data):
            calls.append((op, data)); return good
        assert run_owned(d, fake)['state'] == 'owned_advice_contract_verified'
        assert run_owned(d, fake)['state'] == 'already_attempted'
        assert calls == [('owned_advice', {'query': QUERY})]
    with tempfile.TemporaryDirectory() as d:
        def failed(op, data): raise TimeoutError()
        assert run_owned(d, failed)['state'] == 'outcome_unknown'
        assert run_owned(d, failed)['state'] == 'already_attempted'
    print('17 offline assertions PASS; 0 live model calls; 0 paid calls')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--execute-owned', action='store_true')
    args = p.parse_args()
    if not args.execute_owned:
        self_test(); return
    from .federation import gateway
    directory = os.environ.get('MSW_DATA_DIR')
    if not directory:
        p.error('Existing private MSW_DATA_DIR required')
    print(json.dumps(run_owned(directory, gateway), ensure_ascii=False))


if __name__ == '__main__': main()
