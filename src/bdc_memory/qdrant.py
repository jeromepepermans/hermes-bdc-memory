"""Minimal Qdrant REST client (standard library only).

Design rules:

* the read path and the write path use **different keys**. ``client_for(cfg,
  role="read")`` reads the read-only variable, ``role="write"`` the write one;
  nothing here ever falls back from one to the other;
* keys are never logged, printed, or embedded in an exception message;
* only the endpoints needed by ``apply`` are implemented: health, collection
  read, collection create. No point API, no delete, no snapshot;
* every call is bounded by a timeout and raises ``QdrantUnavailable`` on a
  network problem, so callers can degrade instead of hanging.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from bdc_memory.config import DISTANCES, Config


class QdrantError(RuntimeError):
    """A Qdrant call returned an unexpected answer."""


class QdrantUnavailable(QdrantError):
    """Qdrant could not be reached at all."""


@dataclass(frozen=True)
class CollectionSpec:
    name: str
    vector_size: int
    distance: str = "Cosine"


@dataclass(frozen=True)
class CollectionState:
    status: str  # created | exists | mismatch
    detail: str = ""
    config: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Client:
    url: str
    # repr=False: a dataclass repr would print the key into logs and tracebacks.
    api_key: str | None = field(default=None, repr=False)
    timeout: float = 5.0

    def _request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> tuple[int, Any]:
        base = self.url.rstrip("/")
        target = base + path
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        headers = {"Accept": "application/json"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if self.api_key:
            headers["api-key"] = self.api_key
        request = urllib.request.Request(target, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read(65536).decode("utf-8", "replace")
                return response.status, _parse(raw)
        except urllib.error.HTTPError as exc:
            raw = exc.read(65536).decode("utf-8", "replace") if exc.fp else ""
            return exc.code, _parse(raw)
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise QdrantUnavailable(f"cannot reach qdrant at {_safe_url(self.url)}: {exc}") from exc

    def health(self) -> bool:
        try:
            status, _ = self._request("GET", "/healthz")
        except QdrantUnavailable:
            return False
        return status == 200

    def get_collection(self, name: str) -> dict[str, Any] | None:
        status, payload = self._request("GET", f"/collections/{urllib.parse.quote(name, safe='')}")
        if status == 404:
            return None
        if status != 200:
            raise QdrantError(f"reading collection {name} failed with HTTP {status}")
        result = payload.get("result") if isinstance(payload, dict) else None
        return result if isinstance(result, dict) else None

    def create_collection(self, spec: CollectionSpec) -> None:
        body = {"vectors": {"size": spec.vector_size, "distance": spec.distance}}
        status, payload = self._request(
            "PUT", f"/collections/{urllib.parse.quote(spec.name, safe='')}", body
        )
        if status not in (200, 201):
            reason = payload.get("status", {}).get("error") if isinstance(payload, dict) else ""
            raise QdrantError(f"creating collection {spec.name} failed with HTTP {status}: {reason}")

    def ensure_collection(self, spec: CollectionSpec) -> CollectionState:
        """Create the collection once; never recreate one that exists."""
        existing = self.get_collection(spec.name)
        if existing is None:
            self.create_collection(spec)
            created = self.get_collection(spec.name)
            if created is None:
                raise QdrantError(f"collection {spec.name} was not created")
            return CollectionState("created", f"collection {spec.name} created", created)
        size, distance = _vectors_config(existing)
        if size == spec.vector_size and distance.lower() == spec.distance.lower():
            return CollectionState("exists", f"collection {spec.name} already matches", existing)
        return CollectionState(
            "mismatch",
            f"collection {spec.name} exists with size={size} distance={distance}, "
            f"configuration asks for size={spec.vector_size} distance={spec.distance}",
            existing,
        )


def _parse(raw: str) -> dict[str, Any]:
    try:
        data = json.loads(raw) if raw else {}
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _safe_url(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit((parts.scheme, parts.hostname or "", parts.path, "", ""))


def _vectors_config(collection: dict[str, Any]) -> tuple[int, str]:
    params = collection.get("config", {}).get("params", {})
    vectors = params.get("vectors", {})
    if isinstance(vectors, dict) and "size" in vectors:
        return int(vectors.get("size", 0)), str(vectors.get("distance", ""))
    return 0, "named-vectors"


def spec_from_config(cfg: Config) -> CollectionSpec:
    return CollectionSpec(
        name=cfg.qdrant.collection,
        vector_size=cfg.index.vector_size,
        distance=DISTANCES.get(cfg.index.distance, "Cosine"),
    )


def client_for(cfg: Config, role: str, timeout: float | None = None) -> Client:
    """Build a client for one role; the two roles never share a key."""
    if role == "read":
        env_name = cfg.qdrant.readonly_key_env
    elif role == "write":
        env_name = cfg.qdrant.write_key_env
    else:
        raise ValueError(f"unknown role {role!r}: expected 'read' or 'write'")
    key = os.environ.get(env_name) or None
    return Client(cfg.qdrant.url, key, timeout if timeout is not None else cfg.checks.http_timeout_seconds)


def key_present(cfg: Config, role: str) -> bool:
    name = cfg.qdrant.write_key_env if role == "write" else cfg.qdrant.readonly_key_env
    return bool(os.environ.get(name))
