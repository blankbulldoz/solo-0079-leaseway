from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from leaseway.errors import Invalid, Missing

ROOT = Path(__file__).resolve().parents[2]
STATIC = {
    '/': ('web/index.html', 'text/html; charset=utf-8'),
    '/screen.css': ('web/screen.css', 'text/css; charset=utf-8'),
    '/app.js': ('web/app.js', 'text/javascript; charset=utf-8'),
    '/views.js': ('web/views.js', 'text/javascript; charset=utf-8'),
    '/words.js': ('web/words.js', 'text/javascript; charset=utf-8'),
    '/timeline.js': ('web/timeline.js', 'text/javascript; charset=utf-8'),
    '/pd/': ('web/pd.html', 'text/html; charset=utf-8'),
    '/pd.html': ('web/pd.html', 'text/html; charset=utf-8'),
    '/pd.js': ('web/pd.js', 'text/javascript; charset=utf-8'),
    '/pd-views.js': ('web/pd-views.js', 'text/javascript; charset=utf-8'),
    '/pd-timeline.js': ('web/pd-timeline.js', 'text/javascript; charset=utf-8'),
    '/pd-words.js': ('web/pd-words.js', 'text/javascript; charset=utf-8'),
    '/examples/yard.json': ('examples/yard.json', 'application/json; charset=utf-8'),
    '/examples/pd-fragment.json': ('examples/pd-fragment.json', 'application/json; charset=utf-8'),
    '/examples/pd-sparse32.json': ('examples/pd-sparse32.json', 'application/json; charset=utf-8'),
}


def parameter(query, name):
    values = query.get(name, ())
    if len(values) != 1:
        raise Invalid(f'需提供一个 {name} 查询值')
    return values[0]


def tick_parameter(query):
    value = parameter(query, 'tick')
    if len(value) > 6 or not value.isascii() or not value.isdecimal():
        raise Invalid('tick 必须是非负整数')
    return int(value)


def iaid_parameter(query):
    value = parameter(query, 'iaid')
    if len(value) > 10 or not value.isascii() or not value.isdecimal():
        raise Invalid('IAID 必须是非负整数')
    number = int(value)
    if not 0 <= number <= 0xFFFFFFFF:
        raise Invalid('IAID 需为 0–4294967295 的整数')
    return number


def optional_parameter(query, name):
    values = query.get(name)
    if not values:
        return None
    if len(values) != 1 or not values[0]:
        raise Invalid(f'{name} 查询值无效')
    return values[0]


def route(workspace, method, target, payload):
    url = urlsplit(target)
    query = parse_qs(url.query, keep_blank_values=True, max_num_fields=12)
    path = url.path
    parts = path.strip('/').split('/')
    if path == '/api/recordings':
        if method == 'GET':
            return 200, workspace.catalogue()
        if method == 'POST':
            return 201, workspace.import_recording(payload)
    if path == '/api/handoffs/verify' and method == 'POST':
        return 200, workspace.verify(payload)
    if len(parts) == 3 and parts[:2] == ['api', 'handoffs'] and method == 'GET':
        return 200, workspace.handoff(parts[2])
    if len(parts) == 4 and parts[:2] == ['api', 'recordings']:
        _, _, key, action = parts
        if method == 'GET':
            match action:
                case 'board':
                    return 200, workspace.board(key)
                case 'relays':
                    return 200, workspace.relays(key)
                case 'evidence':
                    return 200, workspace.evidence(key)
                case 'frame':
                    return 200, workspace.inspect(key, tick_parameter(query), parameter(query, 'scope'))
                case 'address':
                    return 200, workspace.history(key, parameter(query, 'scope'), parameter(query, 'ip'))
        if method == 'POST':
            match action:
                case 'compare':
                    return 200, workspace.compare(key, payload)
                case 'handoffs':
                    return 201, workspace.seal(key, payload)
    if path == '/api/pd/recordings':
        if method == 'GET':
            return 200, workspace.pd.catalogue()
        if method == 'POST':
            return 201, workspace.pd.import_recording(payload)
    if len(parts) == 5 and parts[:3] == ['api', 'pd', 'recordings'] and method == 'GET':
        _, _, _, key, action = parts
        match action:
            case 'board':
                return 200, workspace.pd.board(key)
            case 'frame':
                return 200, workspace.pd.inspect(
                    key, tick_parameter(query), parameter(query, 'pool'))
            case 'delegation':
                return 200, workspace.pd.delegation(
                    key, parameter(query, 'duid'), iaid_parameter(query),
                    optional_parameter(query, 'pool'))
    raise Missing('没有该入口')
