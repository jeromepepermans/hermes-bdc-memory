"""Hybrid retrieval: sources, ordering, budget, degradation, not-found."""

from __future__ import annotations

import json

from conftest import ROOT

from bdc_memory import search


def _cases():
    return json.loads((ROOT / "fixtures" / "synthetic" / "questions.json").read_text(encoding="utf-8"))["cases"]


def test_every_fixture_question_behaves(corpus_env):
    env, _stub, cfg = corpus_env
    for case in _cases():
        result = search.search(cfg, case["question"], limit=5)
        if case["expect_answer"]:
            assert result.found, case["id"]
            assert case["expected_note"] in [hit.note_id for hit in result.hits], case["id"]
            blob = " ".join(hit.snippet for hit in result.hits).lower()
            assert all(term.lower() in blob for term in case["expected_terms"]), case["id"]
        else:
            assert not result.found, case["id"]
            assert result.hits == [], case["id"]


def test_hits_always_carry_a_source(corpus_env):
    env, _stub, cfg = corpus_env
    result = search.search(cfg, "longueur totale de la flute Mireille")
    assert result.hits
    for hit in result.hits:
        assert hit.path.endswith(".md")
        assert hit.note_id.startswith("note-")
        assert hit.snippet.strip()
        assert 0.0 < hit.score <= 1.0


def test_exact_mode_does_not_call_the_vector_store(corpus_env, monkeypatch):
    env, _stub, cfg = corpus_env
    from bdc_memory import qdrant

    def boom(*args, **kwargs):
        raise AssertionError("vector search must not be called in exact mode")

    monkeypatch.setattr(qdrant.Client, "search", boom)
    result = search.search(cfg, "levadura fresca", mode=search.EXACT)
    assert result.found
    assert all(hit.source == search.EXACT for hit in result.hits)


def test_unavailable_qdrant_degrades_instead_of_failing(corpus_env):
    env, _stub, cfg = corpus_env
    env.write_config(qdrant_url="http://127.0.0.1:1", vector_size=384)  # nothing listens there
    result = search.search(env.cfg, "longueur totale de la flute Mireille")
    assert result.degraded is True
    assert result.found is True  # lexical evidence survives


def test_budget_limits_the_returned_text(corpus_env):
    env, _stub, cfg = corpus_env
    narrow = search.search(cfg, "atelier flute mesure", budget_tokens=40)
    wide = search.search(cfg, "atelier flute mesure", budget_tokens=6000)
    assert narrow.tokens_estimate <= 40
    assert wide.tokens_estimate >= narrow.tokens_estimate
    assert len(narrow.hits) <= len(wide.hits)


def test_a_stale_note_is_flagged(corpus_env):
    env, _stub, cfg = corpus_env
    wiki_note = cfg.resolved(cfg.paths.wiki) / "note-001.md"
    wiki_note.write_text(wiki_note.read_text(encoding="utf-8") + "\n\nédité à la main\n", encoding="utf-8")
    result = search.search(cfg, "longueur totale de la flute Mireille")
    assert any(hit.stale for hit in result.hits)


def test_empty_query_is_not_answered(corpus_env):
    env, _stub, cfg = corpus_env
    result = search.search(cfg, "   ")
    assert result.found is False
