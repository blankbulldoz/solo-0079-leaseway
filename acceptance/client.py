"""Small HTTP client for the Leaseway public API (standard library only)."""
from __future__ import annotations

import json
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


class ApiError(RuntimeError):
    def __init__(self, status, payload, path):
        super().__init__(f'{path}: HTTP {status}: {payload}')
        self.status = status
        self.payload = payload
        self.path = path


class Client:
    def __init__(self, base_url: str, timeout: float = 10.0):
        self.base_url = base_url.rstrip('/')
        self.timeout = timeout
        self.requests = 0

    def _request(self, method, path, body=None):
        data = None
        headers = {}
        if body is not None:
            data = json.dumps(body, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
            headers['Content-Type'] = 'application/json'
        request = Request(self.base_url + path, data=data, headers=headers, method=method)
        self.requests += 1
        try:
            with urlopen(request, timeout=self.timeout) as response:
                return response.status, json.load(response)
        except HTTPError as error:
            try:
                payload = json.load(error)
            except (ValueError, OSError):
                payload = error.read().decode('utf-8', 'replace')
            raise ApiError(error.code, payload, path) from error

    def get(self, path):
        return self._request('GET', path)[1]

    def post(self, path, body):
        return self._request('POST', path, body)[1]

    def catalogue(self):
        return self.get('/api/recordings')

    def import_recording(self, document):
        return self.post('/api/recordings', document)

    def board(self, key):
        return self.get(f'/api/recordings/{key}/board')

    def frame(self, key, scope, tick):
        query = urlencode({'scope': scope, 'tick': tick})
        return self.get(f'/api/recordings/{key}/frame?{query}')

    def address(self, key, scope, ip):
        query = urlencode({'scope': scope, 'ip': ip})
        return self.get(f'/api/recordings/{key}/address?{query}')

    def relays(self, key):
        return self.get(f'/api/recordings/{key}/relays')

    def evidence(self, key):
        return self.get(f'/api/recordings/{key}/evidence')
