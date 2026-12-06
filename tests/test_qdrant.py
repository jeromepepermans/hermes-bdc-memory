"""Qdrant client: protocol, idempotence and credential separation."""

from __future__ import annotations

import os

import pytest
from stub_qdrant import READ_KEY, WRITE_KEY, StubQdrant

from bdc_memory import qdrant


def test_health_and_missing_collection():
    with StubQdrant() as stub:
        client = qdrant.Client(stub.url, WRITE_KEY)
        assert client.health() is True
        assert client.get_collection("absent") is None


def test_create_then_exists_is_idempotent():
    with StubQdrant() as stub:
        client = qdrant.Client(stub.url, WRITE_KEY)
        spec = qdrant.CollectionSpec("notes", 8)
        assert client.ensure_collection(spec).status == "created"
        assert client.ensure_collection(spec).status == "exists"
        assert len(stub.collections) == 1


def test_existing_collection_with_other_size_is_a_mismatch():
    with StubQdrant() as stub:
        client = qdrant.Client(stub.url, WRITE_KEY)
        client.ensure_collection(qdrant.CollectionSpec("notes", 4))
        result = client.ensure_collection(qdrant.CollectionSpec("notes", 8))
        assert result.status == "mismatch"
        assert "size=4" in result.detail


def test_read_only_key_cannot_create():
    with StubQdrant() as stub:
        reader = qdrant.Client(stub.url, READ_KEY)
        assert reader.health() is True
        with pytest.raises(qdrant.QdrantError):
            reader.create_collection(qdrant.CollectionSpec("notes", 8))
        assert stub.collections == {}


def test_anonymous_client_is_rejected_by_a_protected_server():
    with StubQdrant() as stub:
        anonymous = qdrant.Client(stub.url, None)
        with pytest.raises(qdrant.QdrantError):
            anonymous.get_collection("notes")


def test_unreachable_server_raises_unavailable():
    client = qdrant.Client("http://127.0.0.1:1", None, timeout=0.5)
    assert client.health() is False
    with pytest.raises(qdrant.QdrantUnavailable):
        client.get_collection("notes")


def test_the_client_repr_never_leaks_the_key():
    client = qdrant.Client("http://127.0.0.1:6333", "synthetic-secret-value")
    assert "synthetic-secret-value" not in repr(client)
    assert "synthetic-secret-value" not in str(client)


def test_client_for_uses_distinct_variables(synthetic_env, monkeypatch):
    cfg = synthetic_env.cfg
    monkeypatch.setenv(cfg.qdrant.write_key_env, "write-value")
    monkeypatch.setenv(cfg.qdrant.readonly_key_env, "read-value")
    assert qdrant.client_for(cfg, "write").api_key == "write-value"
    assert qdrant.client_for(cfg, "read").api_key == "read-value"
    monkeypatch.delenv(cfg.qdrant.write_key_env)
    assert qdrant.client_for(cfg, "write").api_key is None
    with pytest.raises(ValueError):
        qdrant.client_for(cfg, "admin")


@pytest.mark.qdrant_live
def test_live_qdrant_roundtrip():
    """Runs only where a real Qdrant is provided (CI service container)."""
    url = os.environ.get("BDC_TEST_QDRANT_URL")
    if not url:
        pytest.skip("BDC_TEST_QDRANT_URL is not set")
    write_key = os.environ["BDC_TEST_QDRANT_WRITE_KEY"]
    read_key = os.environ["BDC_TEST_QDRANT_READ_KEY"]

    writer = qdrant.Client(url, write_key, timeout=10.0)
    reader = qdrant.Client(url, read_key, timeout=10.0)
    assert writer.health() is True

    spec = qdrant.CollectionSpec("ci_synthetic_notes", 8)
    assert writer.ensure_collection(spec).status == "created"
    assert writer.ensure_collection(spec).status == "exists"

    # the read-only key must be able to read...
    assert reader.get_collection("ci_synthetic_notes") is not None
    # ...and must be denied a write by the server itself.
    with pytest.raises(qdrant.QdrantError):
        reader.create_collection(qdrant.CollectionSpec("ci_forbidden_notes", 8))
    assert reader.get_collection("ci_forbidden_notes") is None

    status, _ = writer._request("DELETE", "/collections/ci_synthetic_notes")
    assert status == 200
