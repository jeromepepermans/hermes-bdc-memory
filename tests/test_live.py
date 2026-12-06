"""End-to-end tests against a real Qdrant (CI service container only).

They are skipped unless ``BDC_TEST_QDRANT_URL`` is set, so a normal ``pytest`` run
never needs Docker. CI provides the three variables and an ephemeral container.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest
from conftest import ROOT

from bdc_memory import ingest, qdrant, registry, search, verify
from bdc_memory.config import load

pytestmark = pytest.mark.qdrant_live


def _env() -> dict[str, str]:
    url = os.environ.get("BDC_TEST_QDRANT_URL")
    if not url:
        pytest.skip("BDC_TEST_QDRANT_URL is not set")
    return {
        "url": url,
        "write": os.environ["BDC_TEST_QDRANT_WRITE_KEY"],
        "read": os.environ["BDC_TEST_QDRANT_READ_KEY"],
    }


def _config(tmp_path: Path, env: dict[str, str], collection: str):
    vault = tmp_path / "vault"
    (vault / "raw").mkdir(parents=True)
    (vault / "wiki").mkdir()
    for note in sorted((ROOT / "fixtures" / "synthetic" / "corpus").glob("*.md")):
        shutil.copy2(note, vault / "raw" / note.name)
    os.environ["BDC_TEST_WRITE_KEY"] = env["write"]
    os.environ["BDC_TEST_READONLY_KEY"] = env["read"]
    path = tmp_path / "config.toml"
    path.write_text(
        f"""
[paths]
hermes_home = "{tmp_path}/hermes"
vault = "{vault}"
raw = "{vault}/raw"
wiki = "{vault}/wiki"
registry = "{vault}/registry.jsonl"
work_dir = "{tmp_path}/work"

[qdrant]
url = "{env['url']}"
collection = "{collection}"
readonly_key_env = "BDC_TEST_READONLY_KEY"
write_key_env = "BDC_TEST_WRITE_KEY"

[intake]
enabled = true
adapter = "scrib"
extensions = [".md"]

[retrieval]
direct_read_first = true
hybrid_candidates = 20
context_budget_tokens = 6000
exact_search = true
min_score = 0.35

[index]
vector_size = 384
distance = "cosine"
embedding_model = ""
chunk_size = 900
chunk_overlap = 120

[serve]
transport = "stdio"
mcp_name = "bdc-memory-ci"
bind = "127.0.0.1"
port = 8799

[versions]
qdrant_image_tag = "v1.20.3"
python_min = "3.11"

[checks]
timeout_seconds = 10.0
http_timeout_seconds = 10.0
max_scan_entries = 500
""",
        encoding="utf-8",
    )
    return load(path)


def test_live_ingest_search_verify(tmp_path):
    env = _env()
    collection = "ci_e2e_notes"
    cfg = _config(tmp_path, env, collection)
    writer = qdrant.client_for(cfg, "write")
    writer._request("DELETE", f"/collections/{collection}")  # clean slate, if a previous run failed
    try:
        report = ingest.run(cfg)
        assert report.errors == []
        assert report.indexed == 6
        records = registry.load(cfg.resolved(cfg.paths.registry))
        assert len(records) == 6

        second = ingest.run(cfg)
        assert second.indexed == 0 and second.unchanged == 6

        result = search.search(cfg, "Quelle est la longueur totale de la flute Mireille ?")
        assert result.found is True
        assert result.hits[0].path == "note-001.md"
        assert "412" in " ".join(hit.snippet for hit in result.hits)

        absent = search.search(cfg, "What dosage of the antibiotic is prescribed for children?")
        assert absent.found is False

        report_verify = verify.run(cfg, questions=ROOT / "fixtures" / "synthetic" / "questions.json")
        assert report_verify.ok, [check.as_dict() for check in report_verify.checks if not check.ok]
    finally:
        writer._request("DELETE", f"/collections/{collection}")


def test_live_read_only_key_cannot_write(tmp_path):
    env = _env()
    cfg = _config(tmp_path, env, "ci_readonly_probe")
    reader = qdrant.client_for(cfg, "read")
    assert reader.health() is True
    with pytest.raises(qdrant.QdrantError):
        reader.create_collection(qdrant.CollectionSpec("ci_readonly_probe", 8))
    assert reader.get_collection("ci_readonly_probe") is None
