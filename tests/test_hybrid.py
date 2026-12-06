"""The E5 index: separate collection, separate registry, rollback, real fusion."""

from __future__ import annotations

import json
import os

import pytest
from conftest import ROOT
from stub_qdrant import READ_KEY, WRITE_KEY, StubQdrant

from bdc_memory import ingest, retrieval, search

CORPUS = json.loads((ROOT / "fixtures" / "synthetic" / "parity" / "corpus.json").read_text(encoding="utf-8"))
MODEL_DIR = os.environ.get("BDC_E5_MODEL_DIR")

pytestmark = pytest.mark.e5


def _host(tmp_path, monkeypatch):
    from conftest import SyntheticEnv

    env = SyntheticEnv(tmp_path / "hybrid").create(with_notes=0)
    for note in CORPUS["notes"]:
        head = f"---\nid: {note['id']}\nlang: {note['lang']}\nproject: {note['project']}\n---\n\n"
        body = head + f"# {note['title']}\n\n{note['text']}\n"
        (env.raw / f"{note['id']}.md").write_text(body, encoding="utf-8")
    monkeypatch.setenv("BDC_TEST_WRITE_KEY", WRITE_KEY)
    monkeypatch.setenv("BDC_TEST_READONLY_KEY", READ_KEY)
    monkeypatch.setenv("BDC_E5_MODEL_DIR", MODEL_DIR or "")
    return env


@pytest.fixture
def hybrid(tmp_path, monkeypatch):
    if not MODEL_DIR:
        pytest.skip("BDC_E5_MODEL_DIR is not set")
    with StubQdrant() as stub:
        env = _host(tmp_path, monkeypatch)
        env.write_config(qdrant_url=stub.url, vector_size=384)
        cfg = env.cfg
        built = retrieval.build_e5_index(cfg)
        yield env, stub, cfg, built


def test_the_dense_index_is_separate_from_the_historical_one(hybrid):
    env, stub, cfg, built = hybrid
    assert built["collection"] == cfg.qdrant.collection + "_e5"
    assert retrieval.e5_registry(cfg).name.endswith(".e5.jsonl")
    assert cfg.qdrant.collection not in stub.collections, "the historical collection must not appear"
    assert cfg.qdrant.collection + "_e5" in stub.collections
    assert not cfg.resolved(cfg.paths.registry).exists(), "the historical registry is untouched"


def test_hybrid_finds_the_paraphrase_that_lexical_misses(hybrid):
    env, _stub, cfg, _built = hybrid
    case = next(q for q in CORPUS["queries"] if q["id"] == "fr-synonym")
    lexical = search.search(cfg, case["query"])
    assert not lexical.found or case["expect_note"] not in [h.note_id for h in lexical.hits]
    result = retrieval.hybrid_search(cfg, case["query"])
    assert result.found, "the hybrid path must answer where the lexical one cannot"
    assert result.hits[0].note_id == case["expect_note"]


def test_exact_reference_wins_without_a_paraphrase(hybrid):
    env, _stub, cfg, _built = hybrid
    result = retrieval.hybrid_search(cfg, "Que s'est-il passé dans C1159 ?")
    assert result.found
    assert result.hits[0].note_id == "note-ticket-1159"


def test_abstention_on_a_question_the_corpus_cannot_answer(hybrid):
    env, _stub, cfg, _built = hybrid
    result = retrieval.hybrid_search(cfg, "Quel est le taux de cotisation sociale d'un auto-entrepreneur ?")
    assert not result.found
    assert result.hits == []


def test_rollback_removes_only_the_dense_index(hybrid):
    env, stub, cfg, _built = hybrid
    assert ingest.run(cfg).indexed == 6, "the historical ingestion still works"
    historical = cfg.resolved(cfg.paths.registry).read_bytes()

    outcome = retrieval.drop_e5_index(cfg)
    assert outcome["collection_deleted"] and outcome["registry_removed"]
    assert cfg.qdrant.collection in stub.collections, "the historical collection survives"
    assert cfg.qdrant.collection + "_e5" not in stub.collections
    assert not retrieval.e5_registry(cfg).exists()
    assert cfg.resolved(cfg.paths.registry).read_bytes() == historical, "the historical index survives"
