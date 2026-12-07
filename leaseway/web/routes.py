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
    '/examples/yard.json': ('examples/yard.json', 'application/json; charset=utf-8'),
    '/examples/night.json': ('examples/night.json', 'application/json; charset=utf-8'),
    '/examples/identities.json': ('examples/identities.json', 'application/json; charset=utf-8'),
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
    if path == '/api/identities':
        if method == 'GET':
            return 200, workspace.catalogue_identities()
        if method == 'POST':
            return 201, workspace.import_identities(payload)
    if path == '/api/identities/verify' and method == 'POST':
        return 200, workspace.verify_identities(payload)
    if len(parts) == 4 and parts[:2] == ['api', 'identities'] and method == 'GET':
        _, _, key, action = parts
        match action:
            case 'merge':
                return 200, workspace.identities(key)
            case 'verify':
                return 200, workspace.check_identities(key)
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
    raise Missing('没有该入口')
