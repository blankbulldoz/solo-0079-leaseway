"""Deliberately faulty Leaseway services used to prove the acceptance has teeth.

These test doubles live only in the acceptance process.  They reuse the
production HTTP handler and workspace, then corrupt one read-model aspect so
the suite can demonstrate that a wrong result with otherwise identical totals
is rejected.  No production file or running service is touched.
"""
from __future__ import annotations

import sys
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def _production():
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from leaseway.web.server import Handler
    from leaseway.web.workspace import Workspace
    return Handler, Workspace


class FaultWorkspace:
    """Factory returning a Workspace subclass with one injected read-model fault."""

    _cache: dict[str, type] = {}

    @classmethod
    def build(cls, kind: str):
        Handler, Workspace = _production()
        from leaseway.insight.frames import frame

        class Faulty(Workspace):
            def __init__(self, root):
                super().__init__(root)
                self.kind = kind
                self._swaps = {}

            # -- helpers ---------------------------------------------------
            def _swaps_for(self, key):
                """Two addresses and the tick from which their owners are exchanged."""
                if key in self._swaps:
                    return self._swaps[key]
                recording = self.recording(key)
                result = None
                for scope_key, scope in sorted(recording.scopes.items()):
                    dynamic = [str(ip) for ip in scope.addresses()
                               if ip not in scope.reserved]
                    if len(dynamic) < 2:
                        continue
                    first, second = dynamic[0], dynamic[1]
                    for tick in range(recording.horizon):
                        rows = {row['ip']: row for row in
                                frame(recording, tick, scope_key)['active']}
                        left, right = rows.get(first), rows.get(second)
                        if not left or not right or left['client'] == right['client']:
                            continue
                        result = {'scope': scope_key, 'first': first, 'second': second,
                                  'tick': tick}
                        break
                    if result:
                        break
                self._swaps[key] = result
                return result

            def _swap_rows(self, key, scope, rows):
                info = self._swaps_for(key)
                if not info or info['scope'] != scope:
                    return rows
                first, second = info['first'], info['second']
                pair = {row['ip']: row for row in rows if row['ip'] in (first, second)}
                if first in pair and second in pair:
                    pair[first]['client'], pair[second]['client'] = (
                        pair[second]['client'], pair[first]['client'])
                return rows

            def _swap_history(self, key, scrap):
                info = self._swaps_for(key)
                if not info or scrap['scope'] != info['scope']:
                    return scrap
                ip = scrap['ip']
                if ip not in (info['first'], info['second']):
                    return scrap
                other = info['second'] if ip == info['first'] else info['first']
                recording = self.recording(key)

                def counterpart(tick):
                    rows = {row['ip']: row for row in
                            frame(recording, tick, info['scope'])['active']}
                    row = rows.get(other)
                    if row and row['until'] == (rows.get(ip) or {}).get('until'):
                        return row['client']
                    return None

                def swap(claim):
                    if claim and claim['until'] is not None:
                        replacement = counterpart(claim['until'])
                        if replacement:
                            claim['client'] = replacement
                    return claim

                if scrap.get('current'):
                    swap(scrap['current'])
                for row in scrap.get('transitions', []):
                    swap(row.get('after'))
                    swap(row.get('before'))
                return scrap

            def _no_op_events(self, key):
                # Duplicate discovers reuse an offer and repeat selects on a
                # bound address ACK without moving the deadline.
                board = Workspace.board(self, key)
                found = set()
                for row in board['decisions']:
                    if row.get('lease_effect') is None and row.get('ip') \
                            and row.get('reason') in ('existing', 'already_bound'):
                        found.add(row['event']['id'])
                return found

            # -- corrupted read models ------------------------------------
            def board(self, key):
                data = super().board(key)
                if self.kind == 'extend-no-op':
                    events = self._no_op_events(key)
                    for row in data['decisions']:
                        if row['event']['id'] in events and row.get('until') is not None:
                            row['until'] += 3
                return data

            def inspect(self, key, tick, scope):
                data = super().inspect(key, tick, scope)
                if self.kind == 'owner-swap':
                    data['active'] = self._swap_rows(key, scope, data['active'])
                elif self.kind == 'extend-no-op':
                    events = self._no_op_events(key)
                    for row in data['exchanges']:
                        if row['event']['id'] in events and row.get('until') is not None:
                            row['until'] += 3
                return data

            def history(self, key, scope, ip):
                data = super().history(key, scope, ip)
                if self.kind == 'owner-swap':
                    return self._swap_history(key, data)
                return data

        return Faulty

    @classmethod
    def get(cls, kind):
        if kind not in cls._cache:
            cls._cache[kind] = cls.build(kind)
        return cls._cache[kind]


@contextmanager
def faulted_server(kind: str):
    """Serve a fault-injected workspace on a temporary local port."""
    Handler, _ = _production()
    Faulty = FaultWorkspace.get(kind)
    with TemporaryDirectory(prefix=f'leaseway-fault-{kind}-') as directory:
        QuietHandler = type('QuietFaultHandler', (Handler,),
                            {'log_message': lambda *arguments: None})
        server = ThreadingHTTPServer(('127.0.0.1', 0), QuietHandler)
        server.workspace = Faulty(directory)
        import threading
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
