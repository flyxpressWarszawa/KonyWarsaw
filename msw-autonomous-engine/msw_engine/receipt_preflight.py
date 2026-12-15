"""Read-only local receipt snapshot before a Render worker cutover.

This never claims a job, sends an ACK, changes a receipt, reads result
payloads, or verifies a remote lease. A local pass alone never authorizes a
restart.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sqlite3
import time

PENDING = ('ready_to_complete', 'completion_attempted', 'pending',
           'readback_deferred', 'pending_deferred')
KNOWN = frozenset((*PENDING, 'acknowledged'))
MAX_PENDING = 10000


def inspect(path: Path, now: int | None = None) -> dict:
    now = int(time.time()) if now is None else int(now)
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError('receipt_database_missing_or_symlink')
    with sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=5) as db:
        db.execute('PRAGMA query_only=ON')
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='receipts'").fetchone() is None:
            raise ValueError('receipt_table_missing')
        # Intentionally do not select result_json, result_sha256, job_id or
        # lease_token. Pending receipts block restart regardless of payload
        # integrity, so reading private result bodies adds risk without
        # changing the gate.
        rows = db.execute(
            'SELECT state,count(*),min(updated_at) FROM receipts GROUP BY state'
        ).fetchall()
        counts = {state: count for state, count, _ in rows}
        count = sum(counts.get(state, 0) for state in PENDING)
        if count > MAX_PENDING:
            raise ValueError('too_many_pending_receipts_for_preflight')
    oldest = min((stamp for state, _, stamp in rows
                  if state in PENDING and stamp is not None), default=None)
    unknown = {state: value for state, value in counts.items() if state not in KNOWN}
    return {'schema': 'msw.render.local-receipt-preflight.v2',
            'counts_by_state': counts, 'pending_count': count,
            'oldest_pending_age_seconds': max(0, now - oldest)
            if oldest is not None else None,
            'pending_payloads_read': False,
            'pending_digest_validation_performed': False,
            'unknown_states': unknown,
            'local_journal_clear': count == 0 and not unknown,
            'remote_leases_verified': False, 'restart_authorized': False}


def main() -> int:
    parser = argparse.ArgumentParser(description='Read-only MSW Render receipt preflight')
    parser.add_argument('--data-dir', type=Path, required=True)
    args = parser.parse_args()
    try:
        result = inspect(args.data_dir / 'receipts.sqlite3')
    except (ValueError, sqlite3.Error, OSError) as exc:
        print(json.dumps({'schema': 'msw.render.local-receipt-preflight.v2',
                          'local_journal_clear': False,
                          'restart_authorized': False,
                          'error_class': type(exc).__name__}))
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0 if result['local_journal_clear'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
