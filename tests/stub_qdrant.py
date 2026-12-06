"""A stub of the Qdrant REST endpoints this project uses.

It exists so integration tests can exercise the real client code without a
container, without Docker and without a network. It is deliberately strict about
credentials: a read-only key can read and cannot write, exactly like a Qdrant
started with ``QDRANT__SERVICE__READ_ONLY_API_KEY``.

The real thing is exercised separately: see the ``qdrant_live`` marker and the
``integration-qdrant`` CI job.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import unquote, urlsplit

WRITE_KEY = "synthetic-write-key"
READ_KEY = "synthetic-read-key"


class StubQdrant:
    """Threaded HTTP server bound to an ephemeral loopback port."""

    def __init__(self, write_key: str = WRITE_KEY, read_key: str = READ_KEY) -> None:
        self.write_key = write_key
        self.read_key = read_key
        self.collections: dict[str, dict[str, Any]] = {}
        self.requests: list[tuple[str, str, int]] = []
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(self))
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}"

    def __enter__(self) -> StubQdrant:
        self._thread.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


def _make_handler(stub: StubQdrant) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: object) -> None:
            """Keep test output clean."""

        def _send(self, status: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _key(self) -> str:
            return self.headers.get("api-key", "")

        def _authorised(self, write: bool) -> bool:
            key = self._key()
            if write:
                return key == stub.write_key
            return key in (stub.write_key, stub.read_key)

        def _log(self, status: int) -> None:
            stub.requests.append((self.command, urlsplit(self.path).path, status))

        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            if path == "/healthz":
                self._log(200)
                self._send(200, {"title": "qdrant - vector search engine", "version": "stub"})
                return
            if not self._authorised(write=False):
                self._log(401)
                self._send(401, {"status": {"error": "unauthorised"}})
                return
            if path.startswith("/collections/"):
                name = unquote(path.split("/collections/", 1)[1])
                collection = stub.collections.get(name)
                if collection is None:
                    self._log(404)
                    self._send(404, {"status": {"error": "Not found: Collection `" + name + "` doesn't exist!"}})
                    return
                self._log(200)
                self._send(200, {"result": collection, "status": "ok", "time": 0.0})
                return
            if path == "/collections":
                self._log(200)
                self._send(200, {"result": {"collections": [{"name": n} for n in stub.collections]}})
                return
            self._log(404)
            self._send(404, {"status": {"error": "not found"}})

        def do_PUT(self) -> None:
            path = urlsplit(self.path).path
            length = int(self.headers.get("Content-Length", "0") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            if not self._authorised(write=True):
                self._log(403)
                self._send(403, {"status": {"error": "write denied for this key"}})
                return
            if path.startswith("/collections/"):
                name = unquote(path.split("/collections/", 1)[1])
                vectors = body.get("vectors", {})
                vector_params = {"size": vectors.get("size"), "distance": vectors.get("distance")}
                config = {"status": "green", "config": {"params": {"vectors": vector_params}}}
                existing = stub.collections.get(name)
                if existing is not None:
                    if existing["config"]["params"]["vectors"] != config["config"]["params"]["vectors"]:
                        self._log(400)
                        self._send(400, {"status": {"error": "collection already exists with another config"}})
                        return
                    self._log(200)
                    self._send(200, {"result": True, "status": "ok", "time": 0.0})
                    return
                stub.collections[name] = config
                self._log(200)
                self._send(200, {"result": True, "status": "ok", "time": 0.0})
                return
            self._log(404)
            self._send(404, {"status": {"error": "not found"}})

        def do_DELETE(self) -> None:
            path = urlsplit(self.path).path
            if not self._authorised(write=True):
                self._log(403)
                self._send(403, {"status": {"error": "write denied for this key"}})
                return
            if path.startswith("/collections/"):
                name = unquote(path.split("/collections/", 1)[1])
                stub.collections.pop(name, None)
                self._log(200)
                self._send(200, {"result": True, "status": "ok", "time": 0.0})
                return
            self._log(404)
            self._send(404, {"status": {"error": "not found"}})

    return Handler
