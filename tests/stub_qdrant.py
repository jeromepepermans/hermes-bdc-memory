"""A stub of the Qdrant REST endpoints this project uses.

It exists so integration tests can exercise the real client code without a
container, without Docker and without a network. It is deliberately strict about
credentials: a read-only key can read and cannot write, exactly like a Qdrant
started with ``QDRANT__SERVICE__READ_ONLY_API_KEY``.

Vectors are stored as given and searched with a plain dot product, which matches
the behaviour of a cosine collection whose vectors are L2-normalised.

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

    def __init__(self, write_key: str = WRITE_KEY, read_key: str = READ_KEY, port: int = 0) -> None:
        self.write_key = write_key
        self.read_key = read_key
        self.collections: dict[str, dict[str, Any]] = {}
        self.points: dict[str, dict[int, dict[str, Any]]] = {}
        self.requests: list[tuple[str, str, int]] = []
        self._server = ThreadingHTTPServer(("127.0.0.1", port), _make_handler(self))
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

        def _body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or 0)
            try:
                data = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                return {}
            return data if isinstance(data, dict) else {}

        def _authorised(self, write: bool) -> bool:
            key = self.headers.get("api-key", "")
            return key == stub.write_key if write else key in (stub.write_key, stub.read_key)

        def _path(self) -> str:
            return urlsplit(self.path).path.rstrip("/") or "/"

        def _collection(self, path: str) -> str:
            return unquote(path.split("/collections/", 1)[1].split("/")[0])

        def _deny(self) -> None:
            stub.requests.append((self.command, self._path(), 403))
            self._send(403, {"status": {"error": "write denied for this key"}})

        def do_GET(self) -> None:
            path = self._path()
            if path == "/healthz":
                self._send(200, {"title": "qdrant - vector search engine", "version": "stub"})
                return
            if not self._authorised(write=False):
                stub.requests.append(("GET", path, 401))
                self._send(401, {"status": {"error": "unauthorised"}})
                return
            if path == "/collections":
                self._send(200, {"result": {"collections": [{"name": n} for n in stub.collections]}})
                return
            if path.startswith("/collections/"):
                name = self._collection(path)
                collection = stub.collections.get(name)
                if collection is None:
                    self._send(404, {"status": {"error": f"Collection `{name}` doesn't exist!"}})
                    return
                info = json.loads(json.dumps(collection))
                info["points_count"] = len(stub.points.get(name, {}))
                self._send(200, {"result": info, "status": "ok", "time": 0.0})
                return
            self._send(404, {"status": {"error": "not found"}})

        def do_PUT(self) -> None:
            path = self._path()
            body = self._body()
            if not self._authorised(write=True):
                self._deny()
                return
            if path.startswith("/collections/") and path.endswith("/points"):
                name = self._collection(path)
                if stub.collections.get(name) is None:
                    self._send(404, {"status": {"error": "collection not found"}})
                    return
                store = stub.points.setdefault(name, {})
                for point in body.get("points", []):
                    store[int(point["id"])] = {
                        "id": int(point["id"]),
                        "vector": list(point.get("vector") or []),
                        "payload": dict(point.get("payload") or {}),
                    }
                self._send(200, {"result": {"status": "completed"}, "status": "ok", "time": 0.0})
                return
            if path.startswith("/collections/"):
                name = self._collection(path)
                if "/" in path.split("/collections/", 1)[1]:
                    self._send(404, {"status": {"error": "not found"}})
                    return
                vectors = body.get("vectors", {})
                params = {"size": vectors.get("size"), "distance": vectors.get("distance")}
                config = {"status": "green", "config": {"params": {"vectors": params}}}
                existing = stub.collections.get(name)
                if existing is not None and existing["config"]["params"]["vectors"] != params:
                    self._send(400, {"status": {"error": "collection already exists with another config"}})
                    return
                stub.collections[name] = config
                stub.points.setdefault(name, {})
                self._send(200, {"result": True, "status": "ok", "time": 0.0})
                return
            self._send(404, {"status": {"error": "not found"}})

        def do_POST(self) -> None:
            path = self._path()
            body = self._body()
            if not path.startswith("/collections/"):
                self._send(404, {"status": {"error": "not found"}})
                return
            name = self._collection(path)
            if stub.collections.get(name) is None:
                self._send(404, {"status": {"error": "collection not found"}})
                return
            store = stub.points.setdefault(name, {})
            if path.endswith("/points/search"):
                if not self._authorised(write=False):
                    self._send(401, {"status": {"error": "unauthorised"}})
                    return
                vector = list(body.get("vector") or [])
                scored = [
                    {
                        "id": point["id"],
                        "score": sum(a * b for a, b in zip(vector, point["vector"], strict=False)),
                        "payload": point["payload"],
                    }
                    for point in store.values()
                ]
                scored.sort(key=lambda item: item["score"], reverse=True)
                self._send(200, {"result": scored[: int(body.get("limit") or 10)], "status": "ok", "time": 0.0})
                return
            if not self._authorised(write=True):
                self._deny()
                return
            if path.endswith("/points/delete"):
                conditions = (body.get("filter") or {}).get("must") or []
                for condition in conditions:
                    key = condition.get("key")
                    value = (condition.get("match") or {}).get("value")
                    for point_id in [k for k, v in store.items() if v["payload"].get(key) == value]:
                        del store[point_id]
                self._send(200, {"result": {"status": "completed"}, "status": "ok", "time": 0.0})
                return
            self._send(404, {"status": {"error": "not found"}})

        def do_DELETE(self) -> None:
            path = self._path()
            if not self._authorised(write=True):
                self._deny()
                return
            if path.startswith("/collections/"):
                name = self._collection(path)
                stub.collections.pop(name, None)
                stub.points.pop(name, None)
                self._send(200, {"result": True, "status": "ok", "time": 0.0})
                return
            self._send(404, {"status": {"error": "not found"}})

    return Handler
