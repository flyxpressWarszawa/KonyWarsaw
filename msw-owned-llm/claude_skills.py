"""Pinned read-only procedures. Only the signed generation handler dispatches them."""
import base64
import copy
import hashlib
import json
import os
import re

from gateway import Fault

ENV = 'MSW_CLAUDE_PACK_B64'
SHA256 = 'c2c0feb99a38b87fbbc78d918f9ab0c6185608f93c7fbc22c87be9c00f191c43'
COUNT = 28
COMMAND = 'Claude Skills'
SLUG = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*')


def _load():
    encoded = os.environ.get(ENV, '')
    if not 0 < len(encoded) <= 65536:
        raise ValueError
    raw = base64.b64decode(encoded, validate=True)
    if hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError
    rows = json.loads(raw)['skills']
    if not isinstance(rows, list) or len(rows) != COUNT:
        raise ValueError
    index = {}
    for row in rows:
        if not isinstance(row, dict) or any(
            not isinstance(row.get(field), str) or not row[field].strip()
            for field in ('slug', 'title', 'procedure', 'check')
        ):
            raise ValueError
        slug = row['slug']
        if not SLUG.fullmatch(slug) or slug == 'status' or slug in index:
            raise ValueError
        index[slug] = row
    return index


class Catalog:
    def __init__(self):
        self._rows = {}
        self._passed = 0
        try:
            self._rows = _load()
            # Run the same command parser and lookup used for signed requests.
            for slug, row in self._rows.items():
                result = self.dispatch(COMMAND + ' ' + slug)
                if (result['skill'] != row or result['pack_sha256'] != SHA256
                        or result['actions_executed'] or result['tokens_generated'] != 0
                        or not all(row[k] in result['text'] for k in ('title', 'procedure', 'check'))):
                    raise ValueError
                self._passed += 1
        except (ValueError, TypeError, KeyError, RecursionError, Fault):
            # No raw data or parsing errors in logs. Other services keep running.
            self._rows = {}
            self._passed = 0

    def status(self):
        ready = len(self._rows) == self._passed == COUNT
        return {'ready': ready, 'count': len(self._rows), 'passed': self._passed,
                'sha256': SHA256 if ready else None}

    def dispatch(self, prompt):
        if prompt != COMMAND and not prompt.startswith(COMMAND + ' '):
            return None
        slug = prompt[len(COMMAND) + 1:]
        if not SLUG.fullmatch(slug):
            raise Fault('invalid_skill_command', 400)
        if slug == 'status':
            state = self.status()
            text = (f"Sprawdzono {state['passed']} z {COUNT} procedur."
                    if state['ready'] else 'Pakiet procedur jest niedostępny.')
            result = {'claude_skills': state, 'text': text, 'pack_sha256': state['sha256']}
        else:
            if not self._rows:
                raise Fault('skill_pack_unavailable', 503)
            if slug not in self._rows:
                raise Fault('unknown_skill', 404)
            row = copy.deepcopy(self._rows[slug])
            text = f"{row['title']}\n\n{row['procedure']}\n\nKontrola wyniku\n{row['check']}"
            result = {'skill': row, 'text': text, 'pack_sha256': SHA256}
        return {**result, 'runtime': 'local_retrieval', 'model': None,
                'tokens_generated': 0, 'prompt_tokens': 0, 'inference_performed': False,
                'training_performed': False, 'actions_executed': False}
