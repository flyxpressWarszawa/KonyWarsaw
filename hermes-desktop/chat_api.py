"""Hermes Browser Extension BCP v2 adapter. History lives in process memory."""
import asyncio
import json
import re
import time

from aiohttp import web

import central

DRAFT = re.compile(r'hermes-browser-extension-\d{14}-[0-9a-f]{6}')
# Refuse clear personal contact data, payment details and credentials in the composer.
PRIVATE = re.compile(
    r'(?i)(?:[\w.+-]+@[\w.-]+\.[a-z]{2,}|(?:\d[ .()-]*){9}'
    r'|(?:hasło|password|api[_ -]?key|token|sekret|secret)\s*[:=]\s*\S'
    r'|bearer\s+\S{8,}|(?:sk-|gh[pousr]_|github_pat_)[a-z0-9_-]{12,})')
UNAVAILABLE = 'Centralny model Hermesa jest niedostępny. Spróbuj ponownie później.'
TEXT_ONLY = 'Wpisz wiadomość tekstową bez załączników i danych prywatnych. Czat nie wysyła treści karty.'


def configured():
    try:
        return bool(central.configured())
    except Exception:
        return False


def _fail(message, status=422):
    # 4xx marks a definite refusal. The native panel recovers ambiguous 5xx for up to 180s.
    return web.json_response({'error': {'message': message}}, status=status)


def _text(data):
    # The extension also sends a system prompt, tool instructions and page data.
    # Only extract the human's composer text from the redacted envelope.
    messages = data['messages']
    if not isinstance(messages, list) or not messages or messages[-1]['role'] != 'user':
        raise ValueError
    content = messages[-1]['content']
    if not isinstance(content, str) or len(content) > 48000:
        raise ValueError
    turn = json.loads(content)
    human = turn['human_input']
    if (turn['protocol'] != 'hermes.browser.turn.v2' or human['source'] != 'composer'
            or turn.get('attachment_context', {}).get('items')
            or turn.get('source_receipt', {}).get('source_counts', {}).get('attachments')
            or turn.get('instruction_transform')):
        raise ValueError
    value = human['text']
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 6000:
        raise ValueError
    checked = value.strip()
    if re.match(r'(?i)^(?:narz[eę]dzie|!tool|/tool)\s+tab_\w+\s+[{]', checked):
        # A Chrome tab number can be as long as a phone number. This form is local only.
        checked = re.sub(r'"tab_id"\s*:\s*[0-9]{1,10}(?=\s*[,}])|"tab_ids"\s*:\s*\[[0-9, ]+\]', '', checked)
    if PRIVATE.search(checked):
        raise ValueError
    value.encode('utf-8')
    return value.strip(), turn


def _messages(history, prompt):
    messages = [{'role': 'user', 'content': prompt}]
    left = 6000 - len(prompt)
    # Keep whole recent pairs only, up to four preceding exchanges.
    for end in range(len(history), max(0, len(history) - 8), -2):
        pair = history[end-2:end]
        cost = sum(len(m['content']) for m in pair)
        if cost > left or any(PRIVATE.search(m['content']) for m in pair):
            break
        messages[:0] = [{'role': m['role'], 'content': m['content']} for m in pair]
        left -= cost
    return messages


class NativeChat:
    def __init__(self, ctx):
        self.ctx = ctx
        self.history = {}
        self.model_history = {}
        self.agent = None
        self.lock = asyncio.Lock()

    async def complete(self, request):
        if not configured():
            return _fail(UNAVAILABLE, 409)
        ids = request.headers.getall('X-Hermes-Session-Id', [])
        keys = request.headers.getall('X-Hermes-Session-Key', [])
        if len(ids) != 1 or (keys and ids != keys):
            return _fail('Wybierz sesję Hermesa.', 400)
        sid = ids[0]
        row = self.ctx.get_session(sid)
        if not row and not DRAFT.fullmatch(sid):
            return _fail('Otwórz nową rozmowę w panelu Hermesa.', 409)
        if request.content_type != 'application/json':
            return _fail(TEXT_ONLY, 415)
        try:
            # BCP can carry 48k Unicode characters in addition to a system prompt.
            req = request.clone(client_max_size=256_000)
            data = json.loads((await req.read()).decode('utf-8'))
            prompt, turn = _text(data)
            if self.ctx._bearer[7:] in prompt.encode('utf-8'):
                raise ValueError
        except (ValueError, AttributeError, TypeError, KeyError, IndexError, RecursionError,
                web.HTTPRequestEntityTooLarge):
            return _fail(TEXT_ONLY)
        if self.lock.locked():
            return _fail('Poczekaj na zakończenie poprzedniej odpowiedzi.', 429)
        async with self.lock:
            if not row and len(self.ctx.sessions) >= 32:
                return _fail('Osiągnięto limit sesji. Otwórz istniejącą rozmowę.', 409)
            if not row:
                row = self.ctx.create(sid)
            history = self.history.get(sid, [])
            model_history = self.model_history.get(sid, [])
            try:
                answer = await self.agent.route(sid, prompt, turn, request) if self.agent else None
                conversation = answer is None
                if conversation:
                    answer = await central.infer(_messages(model_history, prompt))
                if (not isinstance(answer, str) or not answer.strip() or len(answer) > 32000
                        or self.ctx._bearer[7:] in answer.encode('utf-8')):
                    raise ValueError
            except Exception:
                # No provider exception, request text, endpoint or token in responses or logs.
                return _fail(UNAVAILABLE, 409)
            now = time.time()
            history.extend([{'role': 'user', 'content': prompt, 'timestamp': now},
                            {'role': 'assistant', 'content': answer, 'timestamp': now + 0.001}])
            self.history[sid] = history[-8:]
            if conversation:
                self.model_history[sid] = (model_history + history[-2:])[-8:]
            row.update(message_count=len(self.history[sid]), last_active=now)
        if data.get('stream') is True:
            chunk = json.dumps({'choices': [{'delta': {'content': answer}}]}, ensure_ascii=False)
            return web.Response(text='data: ' + chunk + '\n\ndata: [DONE]\n\n',
                                content_type='text/event-stream', charset='utf-8')
        return web.json_response({'choices': [{'message': {'role': 'assistant', 'content': answer}}]})
