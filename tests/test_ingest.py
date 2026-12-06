"""Ingestion: incremental, idempotent, resumable, prunable."""

from __future__ import annotations

from stub_qdrant import WRITE_KEY

from bdc_memory import ingest, qdrant, registry


def test_ingest_indexes_the_corpus(corpus_env):
    env, stub, cfg = corpus_env
    records = registry.load(cfg.resolved(cfg.paths.registry))
    assert len(records) == 6
    assert sum(entry["chunks"] for entry in records.values()) == len(stub.points[cfg.qdrant.collection])
    for note_id, entry in records.items():
        assert (cfg.resolved(cfg.paths.wiki) / entry["path"]).is_file(), note_id


def test_second_ingest_is_a_no_op(corpus_env):
    env, stub, cfg = corpus_env
    config_before = cfg.resolved(cfg.paths.registry).read_bytes()
    report = ingest.run(cfg)
    assert report.indexed == 0
    assert report.unchanged == 6
    assert cfg.resolved(cfg.paths.registry).read_bytes() == config_before


def test_changed_note_is_reindexed_without_duplicates(corpus_env):
    env, stub, cfg = corpus_env
    note = env.raw / "001-fr-atelier-flute.md"
    note.write_text(note.read_text(encoding="utf-8") + "\n\nNouvelle note ajoutée.\n", encoding="utf-8")
    report = ingest.run(cfg)
    assert report.indexed == 1
    points = stub.points[cfg.qdrant.collection].values()
    note_points = [point for point in points if point["payload"]["note_id"] == "note-001"]
    entry = registry.load(cfg.resolved(cfg.paths.registry))["note-001"]
    assert len(note_points) == entry["chunks"]


def test_removed_note_is_pruned(corpus_env):
    env, stub, cfg = corpus_env
    (env.raw / "003-de-lager-notizen.md").unlink()
    report = ingest.run(cfg)
    assert report.pruned == 1
    assert "note-003" not in registry.load(cfg.resolved(cfg.paths.registry))
    assert not any(
        point["payload"]["note_id"] == "note-003" for point in stub.points[cfg.qdrant.collection].values()
    )
    assert not (cfg.resolved(cfg.paths.wiki) / "note-003.md").exists()
    assert (env.raw / "001-fr-atelier-flute.md").is_file(), "raw is never touched"


def test_dry_run_writes_nothing(corpus_env):
    env, stub, cfg = corpus_env
    registry_before = cfg.resolved(cfg.paths.registry).read_bytes()
    points_before = len(stub.points[cfg.qdrant.collection])
    (env.raw / "007-en-new.md").write_text("---\nid: note-007\nlang: en\n---\n\n# New\n\nBody.\n", encoding="utf-8")
    report = ingest.run(cfg, dry_run=True)
    assert report.indexed == 1
    assert cfg.resolved(cfg.paths.registry).read_bytes() == registry_before
    assert len(stub.points[cfg.qdrant.collection]) == points_before


def test_ingest_refuses_an_unpinned_dimension(synthetic_env):
    cfg = synthetic_env.cfg  # vector_size = 0 in the fixture
    import pytest

    with pytest.raises(ingest.IngestError, match="vector_size is 0"):
        ingest.run(cfg)


def test_ingest_refuses_a_collection_with_another_dimension(corpus_env):
    env, stub, cfg = corpus_env
    qdrant.Client(stub.url, WRITE_KEY, collection=cfg.qdrant.collection).delete_note("note-001")
    stub.collections[cfg.qdrant.collection]["config"]["params"]["vectors"]["size"] = 8
    import pytest

    with pytest.raises(ingest.IngestError, match="another dimension"):
        ingest.run(cfg)


def test_registry_is_resumable_after_a_partial_failure(corpus_env, monkeypatch):
    """A failure on one note must not lose the notes already indexed."""
    env, stub, cfg = corpus_env
    new_note = env.raw / "008-fr-nouveau.md"
    new_note.write_text("---\nid: note-008\nlang: fr\n---\n\n# Nouveau\n\nTexte.\n", encoding="utf-8")

    original = qdrant.Client.upsert
    calls = {"count": 0}

    def flaky(self, points):
        calls["count"] += 1
        if calls["count"] == 1:
            raise qdrant.QdrantError("simulated outage")
        return original(self, points)

    monkeypatch.setattr(qdrant.Client, "upsert", flaky)
    report = ingest.run(cfg)
    assert report.errors
    records = registry.load(cfg.resolved(cfg.paths.registry))
    assert "note-001" in records  # already committed before the failure

    monkeypatch.setattr(qdrant.Client, "upsert", original)
    second = ingest.run(cfg)
    assert not second.errors
    assert "note-008" in registry.load(cfg.resolved(cfg.paths.registry))
