from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from leaseway.archive.encoding import canonical, decode
from leaseway.errors import Invalid, Missing
from leaseway.web.routes import ROOT, STATIC, route
from leaseway.web.workspace import Workspace

MAX_BODY = 4 * 1024 * 1024


class Handler(BaseHTTPRequestHandler):
    def send_content(self, status, media_type, data):
        self.send_response(status)
        self.send_header('Content-Type', media_type)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, status, data):
        self.send_content(status, 'application/json; charset=utf-8', canonical(data))

    def body(self):
        if self.headers.get_content_type() != 'application/json':
            raise Invalid('请求体需为 application/json')
        value = self.headers.get('Content-Length', '')
        if not value.isascii() or not value.isdecimal() or len(value) > 8:
            raise Invalid('请求需提供有效的 Content-Length')
        length = int(value)
        if not 0 < length <= MAX_BODY:
            raise Invalid('JSON 请求需大于零且小于等于 4 MiB')
        return decode(self.rfile.read(length))

    def handle_request(self):
        try:
            static = STATIC.get(urlsplit(self.path).path) if self.command == 'GET' else None
            if static:
                relative, media_type = static
                self.send_content(200, media_type, (ROOT / relative).read_bytes())
                return
            payload = self.body() if self.command == 'POST' else None
            status, value = route(self.server.workspace, self.command, self.path, payload)
            self.send_json(status, value)
        except Missing as exc:
            self.send_json(404, {'error': str(exc)})
        except (Invalid, ValueError) as exc:
            self.send_json(400, {'error': str(exc)})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except TimeoutError:
            self.send_json(408, {'error': '读取请求超时'})

    def setup(self):
        self.request.settimeout(10)
        super().setup()

    do_GET = handle_request
    do_POST = handle_request


def make_server(host, port, data):
    workspace = Workspace(data)
    server = ThreadingHTTPServer((host, port), Handler)
    server.workspace = workspace
    return server
