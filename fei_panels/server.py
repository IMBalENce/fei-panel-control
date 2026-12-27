"""Serves the setup page on this PC only."""

import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import config as cfg
from .outputs import KEYS, MODIFIERS, MOUSE_BUTTONS, PAD_BUTTONS, PAD_TRIGGERS
from .protocol import PANELS, PRESSURE_MAX, SKETCH_KNOBS

PAGE = Path(__file__).parent / "web" / "index.html"
UPDATES_PER_SECOND = 30
MAX_BODY = 100_000


def definition():
    """Everything the page needs to know about the panels and the choices."""
    return {
        "panels": PANELS,
        "pressure_max": PRESSURE_MAX,
        "sketch_knobs": SKETCH_KNOBS,
        "keys": list(KEYS),
        "modifiers": list(MODIFIERS),
        "mouse_buttons": list(MOUSE_BUTTONS),
        "pad_buttons": list(PAD_BUTTONS) + list(PAD_TRIGGERS),
        "pad_axes": list(cfg.PAD_AXES),
        "commands": list(cfg.COMMANDS),
        "defaults": {
            kind: {name: {field: default for field, (_, default) in fields.items()}
                   for name, fields in actions.items()}
            for kind, actions in cfg.ACTIONS.items()
        },
    }


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows, address reuse would let a second copy share the port.
    allow_reuse_address = sys.platform != "win32"

    def __init__(self, port, engine):
        self.engine = engine
        super().__init__(("127.0.0.1", port), Handler)
        port = self.server_address[1]
        self.hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def _allowed(self):
        """Refuse other websites. This page can type on the keyboard."""
        origin = self.headers.get("Origin")
        if self.headers.get("Host") in self.server.hosts and (
            origin is None or origin in {f"http://{host}" for host in self.server.hosts}
        ):
            return True
        self._send(403, {"error": "Only this PC's own setup page may connect"})
        return False

    def _send(self, status, content, kind="application/json"):
        body = content if isinstance(content, bytes) else json.dumps(content).encode()
        self.send_response(status)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        if status >= 400:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self._allowed():
            return
        if self.path == "/":
            self._send(200, PAGE.read_bytes(), "text/html")
        elif self.path == "/api/definition":
            self._send(200, definition())
        elif self.path == "/api/config":
            self._send(200, self.server.engine.get_config())
        elif self.path == "/api/live":
            self._stream()
        else:
            self._send(404, {"error": "Not found"})

    def _stream(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        engine, last, previous, sent = self.server.engine, 0, None, 0.0
        try:
            while not engine.stopping.is_set():
                state = engine.snapshot(last)
                last = state["last_event"]
                body = json.dumps(state)
                now = time.monotonic()
                if body != previous or now - sent > 1:
                    self.wfile.write(f"data: {body}\n\n".encode())
                    self.wfile.flush()
                    previous, sent = body, now
                time.sleep(1 / UPDATES_PER_SECOND)
        except OSError:
            pass  # The page was closed.

    def do_POST(self):
        if not self._allowed():
            return
        if self.path != "/api/command" or self.headers.get_content_type() != "application/json":
            self._send(404, {"error": "Not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= MAX_BODY:
                raise cfg.ConfigError("Request size not accepted")
            request = json.loads(self.rfile.read(length))
            if request["command"] == "quit":
                # shutdown() waits for the server loop, so it needs its own thread.
                threading.Thread(target=self.server.shutdown).start()
            else:
                self.server.engine.command(request["command"], request.get("arguments", {}))
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            self._send(400, {"error": str(exc)})
        except OSError as exc:
            self._send(500, {"error": str(exc)})
        else:
            self._send(200, {"ok": True})
