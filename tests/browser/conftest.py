"""Local request controls that also work under a controlling service worker."""

import socket
from contextlib import contextmanager
from dataclasses import dataclass, field
from threading import Event, Lock, Thread
from urllib.parse import urlsplit

import pytest
from werkzeug.serving import WSGIRequestHandler, make_server


@dataclass
class _RequestControl:
    effect: str
    received: Event = field(default_factory=Event)
    release: Event = field(default_factory=Event)


class _ControlledServer:
    def __init__(self, app):
        self._controls = {}
        self._lock = Lock()
        state = self

        class Handler(WSGIRequestHandler):
            def run_wsgi(self):
                key = self.command, urlsplit(self.path).path
                with state._lock:
                    control = state._controls.get(key)
                if not control:
                    return super().run_wsgi()

                control.received.set()
                if not control.release.wait(timeout=15):
                    self.send_error(504, "Test request gate timed out")
                    return
                if control.effect == "disconnect":
                    self.close_connection = True
                    try:
                        self.connection.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    return
                if control.effect == "unavailable":
                    state._send_unavailable(self)
                    return
                return super().run_wsgi()

        self.server = make_server("127.0.0.1", 0, app, threaded=True, request_handler=Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @staticmethod
    def _send_unavailable(handler):
        body = b"Test service unavailable"
        handler.send_response(503)
        handler.send_header("Content-Type", "text/plain")
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)

    @contextmanager
    def control(self, method, path, effect="proceed", pause=False):
        key = method, path
        control = _RequestControl(effect)
        if not pause:
            control.release.set()
        with self._lock:
            assert key not in self._controls
            self._controls[key] = control
        try:
            yield control.received
        finally:
            with self._lock:
                self._controls.pop(key)
            control.release.set()

    def close(self):
        with self._lock:
            for control in self._controls.values():
                control.release.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


@pytest.fixture
def controlled_server(live_server, browser_app):
    # live_server is a dependency so the standard browser database cleanup runs.
    server = _ControlledServer(browser_app)
    try:
        yield server
    finally:
        server.close()
