"""verify: it must fail when the installation is broken, not just when it is empty."""

from __future__ import annotations

from conftest import ROOT

from bdc_memory import verify


def test_verify_passes_on_a_healthy_corpus(corpus_env):
    env, _stub, cfg = corpus_env
    report = verify.run(cfg, questions=ROOT / "fixtures" / "synthetic" / "questions.json")
    assert report.ok, [check.as_dict() for check in report.checks if not check.ok]
    names = {check.name for check in report.checks}
    assert {"registry", "wiki", "collection", "retrieval", "mcp"} <= names


def test_verify_fails_when_a_note_file_disappears(corpus_env):
    env, _stub, cfg = corpus_env
    (cfg.resolved(cfg.paths.wiki) / "note-002.md").unlink()
    report = verify.run(cfg, questions=ROOT / "fixtures" / "synthetic" / "questions.json")
    assert not report.ok
    assert any(check.name == "wiki" and not check.ok for check in report.checks)


def test_verify_fails_when_the_index_is_empty(corpus_env):
    env, stub, cfg = corpus_env
    stub.points[cfg.qdrant.collection].clear()
    report = verify.run(cfg, questions=ROOT / "fixtures" / "synthetic" / "questions.json")
    assert not report.ok
    assert any(check.name == "collection" and not check.ok for check in report.checks)


def test_verify_reports_unanswered_questions(corpus_env):
    env, _stub, cfg = corpus_env
    empty = env.root / "questions-empty.json"
    empty.write_text('{"cases": []}', encoding="utf-8")
    report = verify.run(cfg, questions=empty)
    assert report.ok  # nothing to check, but the structural checks still ran
    assert any("not exercised" in check.detail for check in report.checks)
