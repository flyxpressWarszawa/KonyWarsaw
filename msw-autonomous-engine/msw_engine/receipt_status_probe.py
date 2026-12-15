"""One bounded, status-only comparison of a pending local receipt.

No result body, lease token, or payload is read from the journal. This is a
diagnostic, not a drain or an authorization to restart the worker.
"""
from __future__ import annotations

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import time
from urllib.parse import urlsplit

from .client import Client, TransportError


def _read_only(path: Path):
    if path.is_symlink() or not path.is_file():
        raise ValueError('database_missing_or_symlink')
    db = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=5)
    db.execute('PRAGMA query_only=ON')
    return db


def _circuit_clear(path: Path, origin: str, now: float) -> bool:
    with closing(_read_only(path)) as db:
        row = db.execute(
            'SELECT failures,open_until,probe_until FROM origins WHERE origin=?',
            (origin,)).fetchone()
    # Do not consume a recovery probe reserved for the live worker.
    return bool(row and row[0] == 0 and row[1] <= now and row[2] <= now)


def probe(data_dir: Path, client: Client, *, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    result = {'schema': 'msw.render.receipt-status-probe.v1',
              'request_count': 0, 'restart_authorized': False,
              'remote_leases_verified': False}
    with closing(_read_only(data_dir / 'receipts.sqlite3')) as db:
        row = db.execute(
            "SELECT job_id,payload_sha256,result_sha256,state FROM receipts "
            "WHERE state='readback_deferred' ORDER BY updated_at,job_id LIMIT 1"
        ).fetchone()
    if row is None:
        return {**result, 'state': 'no_deferred_sample'}
    job_id, payload_sha, result_sha, local_state = row
    if (not isinstance(job_id, str) or not job_id or
            any(not isinstance(digest, str) or len(digest) != 64 or
                any(ch not in '0123456789abcdef' for ch in digest)
                for digest in (payload_sha, result_sha))):
        return {**result, 'state': 'invalid_local_metadata'}
    origin_parts = urlsplit(client.wordpress_url)
    origin = origin_parts.scheme + '://' + (origin_parts.hostname or '')
    if not _circuit_clear(data_dir / 'transport-recovery.sqlite3', origin, now):
        return {**result, 'state': 'circuit_not_clear'}
    result['request_count'] = 1
    try:
        remote = client.send('status', {'job_id': job_id})
    except TransportError as exc:
        return {**result, 'state': 'status_unavailable', 'error_class': type(exc).__name__}
    id_match = remote.get('id') == job_id
    payload_match = remote.get('payload_sha256') == payload_sha
    result_match = remote.get('result_sha256') == result_sha
    return {**result, 'state': 'matched' if
            id_match and payload_match and result_match and
            remote.get('state') in ('completed', 'failed') else 'not_matched',
            'id_match': id_match, 'payload_digest_match': payload_match,
            'result_digest_match': result_match, 'local_state': local_state,
            'remote_state': remote.get('state') if remote.get('state') in
            ('completed', 'failed', 'pending', 'leased') else 'other'}


def main() -> int:
    parser = argparse.ArgumentParser(description='One status-only MSW receipt comparison')
    parser.add_argument('--data-dir', type=Path, required=True)
    args = parser.parse_args()
    try:
        if Path(os.environ['MSW_DATA_DIR']).resolve() != args.data_dir.resolve():
            raise ValueError('circuit_directory_mismatch')
        client = Client(*(os.environ[k] for k in
                          ('MSW_WP_URL', 'MSW_TRANSPORT_URL', 'MSW_NODE', 'MSW_SECRET')))
        result = probe(args.data_dir, client)
    except (KeyError, ValueError, sqlite3.Error, OSError) as exc:
        result = {'schema': 'msw.render.receipt-status-probe.v1',
                  'state': 'probe_unavailable', 'error_class': type(exc).__name__,
                  'request_count': 0, 'restart_authorized': False,
                  'remote_leases_verified': False}
    print(json.dumps(result, sort_keys=True))
    return 0 if result['state'] == 'matched' else 2


if __name__ == '__main__':
    raise SystemExit(main())
