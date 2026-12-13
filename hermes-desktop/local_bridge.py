"""MSW localhost adapter for the pinned browser companion, without a model or chat API."""
import asyncio
import hmac
import importlib.util
import json
import re
import secrets
import sys
import tempfile
import time
from pathlib import Path

from aiohttp import web

HOST = '127.0.0.1'
PORT = 8642
TOOLS = frozenset(('tab_list', 'tab_snapshot', 'tab_scroll', 'tab_click', 'tab_type'))
SCROLL = {'scroll_up':'up', 'scroll_down':'down'}
# A narrow text gate in addition to the extension’s target-sensitive field checks.
# Never support keypresses, newlines, URLs, long identifiers or credential-shaped values.
SENSITIVE = re.compile(
    r'(?i)(?:\b(?:has[lł]o|has[lł]a|password|passwd|passphrase|secret|login|token|'
    r'authorization|bearer|pin|otp|kod|cvv|cvc|api|api[ _-]?key|klucz|credentials?)\b'
    r'|(?:\d[ .-]*){4}|[a-z0-9_-]{24}|(?:https?|www)\b|[a-zA-Z]+[0-9]+[a-zA-Z])')

WIRE = frozenset(('browser_tabs', 'browser_snapshot', 'browser_scroll',
                  'browser_click', 'browser_type', 'controller.noop'))


def _load():
    root = Path('/opt/hermes-companion')
    if not root.is_dir():
        root = Path(__file__).resolve().parents[1] / 'source/hermes-browser-extension-main/companion-plugin'
    # A fresh package per start keeps the upstream in-memory registry and tickets isolated.
    name = '_msw_companion_' + secrets.token_hex(8)
    spec = importlib.util.spec_from_file_location(name, root / '__init__.py',
                                                   submodule_search_locations=[str(root)])
    plugin = importlib.util.module_from_spec(spec)
    sys.modules[name] = plugin
    spec.loader.exec_module(plugin)
    if plugin.status_route.plugin_version() != '0.4.2':
        raise RuntimeError('Unexpected companion build')
    return plugin


class _State:
    def __init__(self, directory):
        self.data_dir = Path(directory)

    def get(self, key, default=None):
        return default


class _Context:
    profile_name = 'default'

    def __init__(self, token, directory):
        self.state = _State(directory)
        self.tools, self.hooks, self.sessions = {}, {}, {}
        self._bearer = ('Bearer ' + token).encode()
        self.create()

    def get_config(self, key, default=None):
        return False if key == 'durable_receipts' else default

    def register_tool(self, *, name, handler, **metadata):
        self.tools[name] = handler

    def register_hook(self, name, handler):
        self.hooks[name] = handler

    def register_platform_handler(self, platform, factory):
        if platform != 'api_server':
            raise ValueError('Unexpected plugin platform')
        self.wire = factory

    def register_skill(self, name, path):
        # No skill runner or prompt interpreter is present.
        pass

    def _check_auth(self, request):
        values = request.headers.getall('Authorization', [])
        if len(values) != 1 or not hmac.compare_digest(values[0].encode(), self._bearer):
            return web.json_response({'error': 'unauthorized'}, status=401,
                                     headers={'Cache-Control': 'no-store'})

    async def _ensure_session_db_async(self):
        return self

    def get_session(self, sid):
        return self.sessions.get(sid) if isinstance(sid, str) else None

    def create(self):
        if len(self.sessions) >= 32:
            raise web.HTTPTooManyRequests()
        sid = 'msw-' + secrets.token_hex(16)
        self.sessions[sid] = dict(id=sid, session_id=sid, title='MSW · Sterowanie kartami',
                                  profile='default', source='hermes_browser', started_at=int(time.time()),
                                  message_count=0, transport='rest')
        return self.sessions[sid]


class _Registration:
    """Restrict the offered actions before the upstream handler mints its ticket."""
    def __init__(self, request, payload):
        self.headers, self.path, self.rel_url = request.headers, request.path, request.rel_url
        self.transport = request.transport
        self.raw = json.dumps(payload, ensure_ascii=False).encode()
        self.content_length = len(self.raw)
        self.content = self

    async def iter_chunked(self, size):
        for i in range(0, len(self.raw), size):
            yield self.raw[i:i+size]


async def _body(request):
    if request.content_type != 'application/json':
        raise web.HTTPUnsupportedMediaType()
    try:
        data = json.loads((await request.read()).decode('utf-8'))
    except (UnicodeError, ValueError, RecursionError):
        raise web.HTTPBadRequest() from None
    if not isinstance(data, dict):
        raise web.HTTPBadRequest()
    return data


def _application(token, extension_id, directory, plugin):
    ctx = _Context(token, directory)
    plugin.register(ctx)
    if not TOOLS.issubset(ctx.tools):
        raise RuntimeError('Companion tools unavailable')
    origin = 'chrome-extension://' + extension_id
    ctrl, status = plugin.control_routes, plugin.status_route
    register_path, ws_path = ctrl.CONTROL_REGISTER_PATH, ctrl.CONTROL_WS_PATH
    # Bind just the required native routes. No profile inventory, page uploads or arbitrary tool invocation.
    native = web.Application()
    ctx.wire(native, ctx)
    handlers = {(route.method, route.resource.canonical): route.handler
                for route in native.router.routes()}
    native_register = handlers['POST', register_path]
    native_ws = handlers['GET', ws_path]
    native_status = status.make_dynamic_status_handler(
        ctx, tools=ctx.tools, hooks=ctx.hooks, version=status.plugin_version(),
        routes=[status.ROUTE_PATH, register_path, ws_path])
    slots = asyncio.Semaphore(1)

    @web.middleware
    async def guard(request, handler):
        origins = request.headers.getall('Origin', [])
        if (request.remote != HOST or request.headers.getall('Host', []) != [f'{HOST}:{PORT}']
                or (origins and origins != [origin])):
            raise web.HTTPForbidden()
        if request.method == 'OPTIONS':
            if not origins:
                raise web.HTTPForbidden()
            return web.Response(status=204, headers={
                'Access-Control-Allow-Origin': origin,
                'Access-Control-Allow-Headers': 'Authorization, Content-Type',
                'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
                'Cache-Control': 'no-store'})
        # The extension always probes /health without credentials. This endpoint has
        # no session data. WS authentication uses the upstream single-use ticket.
        if request.path not in ('/health', ws_path):
            denied = ctx._check_auth(request)
            if denied is not None:
                return denied
        if request.path == ws_path and request.query_string:
            raise web.HTTPUnauthorized()
        result = await handler(request)
        if not result.prepared:
            result.headers['Cache-Control'] = 'no-store'
            result.headers['X-Content-Type-Options'] = 'nosniff'
            if origins:
                result.headers['Access-Control-Allow-Origin'] = origin
        return result

    app = web.Application(middlewares=[guard], client_max_size=64_000)

    async def health(request):
        return web.json_response(dict(status='ok', platform='hermes-agent',
                                      service='MSW browser companion adapter', chat=False))

    async def capabilities(request):
        return web.json_response({'features': {
            'session_resources': True, 'session_chat': False, 'session_chat_streaming': False,
            'browser_extension_pairing': False, 'models_api': False, 'chat_completions': False,
        }, 'endpoints': {'sessions': '/api/sessions'}, 'msw_tools': sorted((TOOLS-{'tab_scroll'}) | SCROLL.keys())})

    async def toolsets(request):
        return web.json_response({'data': [{'name':status.PLUGIN_NAME, 'enabled':True,
                                            'tools':sorted(TOOLS)}]})

    async def sessions(request):
        if request.method == 'POST':
            if request.can_read_body:
                await _body(request)  # Never store request text, client IDs or instructions.
            return web.json_response({'session':ctx.create()}, status=201)
        rows = list(ctx.sessions.values())[::-1]
        try:
            offset = max(0, int(request.query.get('offset', '0')))
            limit = min(32, max(1, int(request.query.get('limit', '32'))))
        except ValueError:
            raise web.HTTPBadRequest() from None
        return web.json_response({'sessions':rows[offset:offset+limit], 'total':len(rows),
                                  'has_more':offset+limit<len(rows)})

    async def session(request):
        row = ctx.get_session(request.match_info['sid'])
        if not row:
            raise web.HTTPNotFound()
        return web.json_response({'session':row, 'messages':[]})

    async def register(request):
        payload = await _body(request)
        if not ctx.get_session(payload.get('session_id')):
            return web.json_response({'error':{'code':'browser_control_session_forbidden'}}, status=403)
        actions = payload.get('capabilities')
        if not isinstance(actions, list):
            raise web.HTTPBadRequest()
        payload['capabilities'] = sorted({a for a in actions if isinstance(a, str) and a in WIRE})
        return await native_register(_Registration(request, payload))

    async def read(request):
        def fail(code, status=400):
            return web.json_response({'error':code}, status=status)
        try:
            data = await _body(request)
        except web.HTTPException as exc:
            return fail('invalid_json',exc.status)
        sid, operation = data.get('session_id'), data.get('tool')
        if not isinstance(operation, str):
            return fail('invalid_tool')
        if not ctx.get_session(sid):
            return fail('unknown_session',404)
        tool, args = operation, {}
        allowed = {'session_id','tool'}
        if operation in SCROLL:
            tool, args = 'tab_scroll', {'direction':SCROLL[operation]}
        elif operation in ('tab_click', 'tab_type'):
            ref = data.get('ref')
            allowed.add('ref')
            if not isinstance(ref, str) or not re.fullmatch(r'@?e[0-9]{1,8}', ref):
                return fail('invalid_ref')
            args['ref'] = '@' + ref.lstrip('@')
            if operation == 'tab_type':
                allowed.add('text')
                value = data.get('text')
                if (not isinstance(value, str) or not 1 <= len(value) <= 240 or not value.strip()
                        or not all(c.isalpha() or c.isdecimal() or c in " .,-?!()" for c in value)
                        or SENSITIVE.search(value) or token in value):
                    return fail('sensitive_or_invalid_text',403)
                args['text'] = value
        elif operation not in ('tab_list','tab_snapshot'):
            return fail('unsupported_tool',403)
        if set(data) != allowed:
            return fail('unexpected_arguments')
        if slots.locked():
            return fail('busy',429)
        # The companion sends commands only to the user's attached session.
        # The original extension holds approvals. Never generate approvals here.
        async with slots:
            raw = await asyncio.to_thread(ctx.tools[tool], args, session_id=sid, profile_name='default')
        try:
            result = json.loads(raw)
        except (TypeError, ValueError):
            result = raw
        if isinstance(result, dict) and result.get('success') is False:
            code = result.get('code')
            return fail(code if isinstance(code,str) and re.fullmatch('[a-z_]{1,64}', code)
                        else 'controller_refused',409)
        return web.json_response({'result':result})

    app.router.add_get('/health', health)
    app.router.add_get('/v1/capabilities', capabilities)
    app.router.add_get('/v1/toolsets', toolsets)
    app.router.add_get('/api/sessions', sessions)
    app.router.add_post('/api/sessions', sessions)
    app.router.add_get('/api/sessions/{sid}', session)
    app.router.add_get('/api/sessions/{sid}/messages', session)
    app.router.add_get(status.ROUTE_PATH, native_status)
    app.router.add_post(register_path, register)
    app.router.add_get(ws_path, native_ws, allow_head=False)
    app.router.add_post('/msw/read', read)
    return app


async def start(token, extension_id):
    """Start one ephemeral gateway. Await runner.cleanup() on shutdown."""
    if not isinstance(token, str) or not re.fullmatch(r'[!-~]{16,512}',token):
        raise ValueError('Invalid local bearer token')
    if not re.fullmatch('[a-p]{32}', extension_id):
        raise ValueError('Invalid extension ID')
    plugin = _load()
    directory = tempfile.TemporaryDirectory(prefix='msw-companion-')
    app = _application(token, extension_id, directory.name, plugin)

    async def cleanup(_app):
        plugin.control_tools._screenshot_stop.set()
        directory.cleanup()
        name = plugin.__name__
        for key in list(sys.modules):
            if key == name or key.startswith(name+'.') or key.endswith('.'+name):
                sys.modules.pop(key,None)

    app.on_cleanup.append(cleanup)
    runner = web.AppRunner(app, access_log=None, shutdown_timeout=3)
    try:
        await runner.setup()
        await web.TCPSite(runner, HOST, PORT).start()
    except BaseException:
        await runner.cleanup()
        raise
    return runner
