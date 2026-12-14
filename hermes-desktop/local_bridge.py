"""MSW localhost adapter for the pinned browser companion, with MSW chat and browser actions."""
import asyncio, base64, ipaddress, math, os, socket, stat
from urllib.parse import urlsplit, unquote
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

import chat_api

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


def _require(ok):
    if not ok:
        raise ValueError("invalid_arguments")


def _validate(schema, value):
    kind = schema['type']
    if kind == 'object':
        props = schema['properties']
        _require(isinstance(value, dict) and set(schema.get('required',())) <= value.keys() <= props.keys())
        for key, v in value.items():
            _validate(props[key], v)
    elif kind == 'array':
        _require(isinstance(value,list) and schema.get('minItems',0)<=len(value)<=schema.get('maxItems',64))
        for v in value:
            _validate(schema['items'], v)
        if schema.get('uniqueItems'):
            _require(len(set(value))==len(value))
    elif kind == 'string':
        _require(isinstance(value,str) and schema.get('minLength',0)<=len(value)<=schema.get('maxLength',2048))
        value.encode('utf-8')
        _require('enum' not in schema or value in schema['enum'])
        _require('pattern' not in schema or re.fullmatch(schema['pattern'],value))
    elif kind == 'boolean':
        _require(type(value) is bool)
    elif kind in ('number','integer'):
        _require(type(value) is int or (kind=='number' and type(value) is float and math.isfinite(value)))
        _require(schema.get('minimum',0)<=value<=schema.get('maximum',2147483647))
    else:
        raise ValueError('unsupported_schema')


def _check_args(schemas, tool, args, token):
    _validate(schemas[tool]['parameters'],args)
    _require(token not in json.dumps(args,ensure_ascii=False))
    if tool=='tab_batch':
        for row in args['actions']:
            _check_args(schemas,'tab_'+row['action'],{k:v for k,v in row.items() if k!='action'},token)
    if not tool.startswith('tab_'):
        return
    for key in ('ref','to_ref'):
        if key in args:
            _require(re.fullmatch(r'@?e[0-9]{1,8}',args[key]))
    if tool=='tab_click':
        _require(set(args)-{'tab_id'} in ({'ref'},{'x','y'}))
    if tool in ('tab_type','tab_fill','tab_select'):
        text=args.get('text',args.get('value',''))
        _require(len(text)<=240 and text.isprintable() and not SENSITIVE.search(text)
                 and not any(c in text for c in '@:/='))
    if tool=='tab_press':
        _require(not args.get('modifiers') and re.fullmatch(
            r'Enter|Return|Tab|Escape|Arrow(Up|Right|Down|Left)|Home|End|PageUp|PageDown|Space|Backspace|Delete',
            args['key']))
    if 'url' in args:
        url=args['url']
        _require(url.isascii() and url.isprintable() and ' ' not in url and chr(92) not in url)
        part=urlsplit(url)
        host=part.hostname or ''
        _require(part.scheme=='https' and part.username is None and part.port in (None,443))
        _require(re.fullmatch(r'(?:[a-z0-9][a-z0-9-]{0,62}\.)+[a-z]{2,63}',host))
        _require(not host.endswith(('.local','.localhost','.internal','.arpa','.lan','.onion','.home','.test')))
        _require(not re.search(r'(?i)(?:token|api[_-]?key|password|secret|bearer|auth|signature)=',unquote(url)))
        _require(token not in unquote(url))
        records=socket.getaddrinfo(host+'.',443,type=socket.SOCK_STREAM)
        _require(records and all(ipaddress.ip_address(r[4][0]).is_global and not ipaddress.ip_address(r[4][0]).is_multicast for r in records))


def _inline_png(folder, before, result):
    path=Path(result.get('screenshot_path','') if isinstance(result,dict) else '')
    _require(path.parent==folder and path not in before and re.fullmatch(r'shot-[0-9a-f]{16}\.png',path.name))
    _require(not folder.is_symlink() and folder.resolve()==folder)
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as image:
        meta=os.fstat(image.fileno())
        _require(stat.S_ISREG(meta.st_mode) and meta.st_nlink==1 and meta.st_uid==os.getuid() and 45<=meta.st_size<=1500000)
        data=image.read(1500001)
    path.unlink()
    _require(data.startswith(bytes.fromhex('89504e470d0a1a0a0000000d49484452')) and data.endswith(bytes.fromhex('49454e44ae426082')))
    return {'dataUrl':'data:image/png;base64,'+base64.b64encode(data).decode('ascii')}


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
        self.schemas, self.owners = {}, {}
        self.tools, self.hooks, self.sessions = {}, {}, {}
        self._bearer = ('Bearer ' + token).encode()
        self.create()

    def get_config(self, key, default=None):
        return False if key == 'durable_receipts' else default

    def register_tool(self, *, name, handler, **metadata):
        self.tools[name] = handler
        self.schemas[name] = metadata["schema"]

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

    def create(self, draft=None):
        if len(self.sessions) >= 32:
            raise web.HTTPTooManyRequests()
        if draft is not None and (not chat_api.DRAFT.fullmatch(draft) or draft in self.sessions):
            raise web.HTTPConflict()
        sid = draft or ('msw-' + secrets.token_hex(16))
        self.owners[sid] = dict(session_id=sid,turn_id=secrets.token_hex(16),task_id=secrets.token_hex(16),profile_name='default')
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
    chat = chat_api.NativeChat(ctx)
    if len(ctx.tools)!=27 or set(plugin.TOOL_NAMES)!=set(ctx.tools):
        raise RuntimeError('Companion tools unavailable')
    origin = 'chrome-extension://' + extension_id
    ctrl, status = plugin.control_routes, plugin.status_route
    register_path, ws_path = ctrl.CONTROL_REGISTER_PATH, ctrl.CONTROL_WS_PATH
    # Bind just the required native routes. No inventory of system profiles or arbitrary tool invocation.
    native = web.Application()
    ctx.wire(native, ctx)
    handlers = {(route.method, route.resource.canonical): route.handler
                for route in native.router.routes()}
    native_register = handlers['POST', register_path]
    native_ws = handlers['GET', ws_path]
    native_status = status.make_dynamic_status_handler(
        ctx, tools=ctx.tools, hooks=ctx.hooks, version=status.plugin_version(),
        routes=[*status.ROUTE_PATHS, register_path, ws_path])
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
                'Access-Control-Allow-Headers': 'Authorization, Content-Type, X-Hermes-Session-Id, X-Hermes-Session-Key',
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
                                      service='MSW browser companion adapter', chat=chat_api.configured()))

    async def capabilities(request):
        available = chat_api.configured()
        return web.json_response({'features': {
            'session_resources': True, 'session_chat': False, 'session_chat_streaming': False,
            'browser_extension_pairing': False, 'models_api': False, 'chat_completions': available,
            'chat_completions_streaming': available,
        }, 'endpoints': {'sessions': '/api/sessions'}, 'msw_tools': sorted(set(ctx.tools) | SCROLL.keys())})

    async def toolsets(request):
        return web.json_response({'data': [{'name':status.PLUGIN_NAME, 'enabled':True,
                                            'tools':sorted(ctx.tools)}]})

    async def sessions(request):
        if request.method == 'POST':
            if request.can_read_body:
                data=await _body(request)
                if data.get('msw_materialize') is True:
                    sid=data.get('id')
                    if not isinstance(sid,str) or not chat_api.DRAFT.fullmatch(sid):
                        raise web.HTTPBadRequest()
                    return web.json_response({'session':ctx.get_session(sid) or ctx.create(sid)})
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
        history = chat.history.get(row['id'], [])
        return web.json_response({'session':row, 'messages':history, 'data':history})

    async def register(request):
        payload = await _body(request)
        if not ctx.get_session(payload.get('session_id')):
            return web.json_response({'error':{'code':'browser_control_session_forbidden'}}, status=403)
        actions = payload.get('capabilities')
        if not isinstance(actions, list):
            raise web.HTTPBadRequest()
        payload['capabilities'] = sorted({a for a in actions if isinstance(a, str) and a in plugin.control_broker.CONTROL_CAPABILITIES})
        return await native_register(_Registration(request, payload))

    async def context(request):
        sid=plugin.context_routes._session_id(request)
        if not ctx.get_session(sid):
            return web.json_response({'error':'unknown_session'},status=404)
        native_handler=handlers[request.method,request.path]
        if request.method!='POST':
            return await native_handler(request)
        if slots.locked():
            return web.json_response({'error':'busy'},status=429)
        async with slots:
            resp=await native_handler(request)
            if resp.status==200:
                # Bind the actual uploaded envelope via the plugin's own reference hook.
                info=json.loads(resp.body)
                ref=dict(delivery='reference',context_hash=info['payload_hash'])
                msg=dict(protocol=info['protocol'], browser_context=ref,
                         source_receipt=dict(ref,protocol=info['protocol'],version=2))
                ctx.owners[sid]['turn_id']=secrets.token_hex(16)
                await asyncio.to_thread(ctx.hooks['pre_llm_call'],**ctx.owners[sid],user_message=json.dumps(msg))
            return resp

    def invoke(sid,tool,args):
        _check_args(ctx.schemas,tool,args,token)
        identity=ctx.owners[sid].copy()
        hook=dict(identity,tool_name=tool,args=args)
        if ctx.hooks['pre_tool_call'](**hook):
            return {'success':False,'code':'context_unavailable'}
        directory=ctx.state.data_dir/'control-screenshots'
        before=set(directory.glob('shot-*.png')) if tool=='tab_screenshot' else set()
        started=time.monotonic()
        raw=ctx.tools[tool](args,**identity)
        try:
            result=json.loads(raw)
        except (ValueError,TypeError):
            result=raw
        failed=isinstance(result,dict) and result.get('success') is False
        ctx.hooks['post_tool_call'](**hook,status='failed' if failed else 'ok',
                                    duration_ms=(time.monotonic()-started)*1000)
        if tool=='tab_screenshot' and not failed:
            return _inline_png(directory,before,result)
        return result

    from browser_agent import BrowserAgent
    chat.agent=BrowserAgent(ctx,slots,invoke,_validate)

    async def shot(request):
        chat.agent.expire()
        sid=request.match_info['sid']
        if not ctx.get_session(sid) or sid not in chat.agent.images:
            raise web.HTTPNotFound()
        return web.json_response({'dataUrl':chat.agent.images[sid][1]})

    async def tools(request):
        if request.method=='GET':
            return web.json_response({'tools':list(ctx.schemas.values())})
        def fail(code,status=400):
            return web.json_response({'error':code},status=status)
        try:
            data=await _body(request)
        except web.HTTPException as exc:
            return fail('invalid_json',exc.status)
        if set(data)!={'session_id','tool','args'}:
            return fail('invalid_arguments')
        sid,tool,args=data['session_id'],data['tool'],data['args']
        if not ctx.get_session(sid):
            return fail('unknown_session',404)
        if not isinstance(tool,str) or tool not in ctx.tools:
            return fail('unknown_tool',403)
        if slots.locked():
            return fail('busy',429)
        async with slots:
            try:
                result=await asyncio.to_thread(invoke,sid,tool,args)
            except (ValueError,OSError,TypeError,KeyError,OverflowError,RecursionError):
                return fail('invalid_arguments_or_unsafe_target')
        if isinstance(result,dict) and result.get('success') is False:
            code=result.get('code')
            return fail(code if isinstance(code,str) and re.fullmatch('[a-z_]{1,64}',code) else 'controller_refused',409)
        return web.json_response({'result':result})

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
    app.router.add_post('/v1/chat/completions', chat.complete)
    app.router.add_get('/api/sessions', sessions)
    app.router.add_post('/api/sessions', sessions)
    app.router.add_get('/api/sessions/{sid}', session)
    app.router.add_get('/api/sessions/{sid}/messages', session)
    app.router.add_get(status.ROUTE_PATH, native_status)
    app.router.add_post(register_path, register)
    app.router.add_get(ws_path, native_ws, allow_head=False)
    app.router.add_get('/msw/chat-shot/{sid}',shot,allow_head=False)
    app.router.add_post('/msw/read', read)
    app.router.add_get('/msw/tools',tools,allow_head=False)
    app.router.add_post('/msw/tools',tools)
    app.router.add_get(status.CONTEXT_STATUS_PATH,context,allow_head=False)
    app.router.add_post(status.CONTEXT_UPLOAD_PATH,context)
    app.router.add_get(status.ACTIONS_PATH,handlers['GET',status.ACTIONS_PATH])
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
