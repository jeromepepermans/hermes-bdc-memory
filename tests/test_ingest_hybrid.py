"""ingest --hybrid: incremental dense indexing driven by the real CLI."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest
from conftest import ROOT
from stub_qdrant import READ_KEY, WRITE_KEY, StubQdrant

from bdc_memory import registry, retrieval, search

CORPUS = json.loads((ROOT / "fixtures" / "synthetic" / "parity" / "corpus.json").read_text(encoding="utf-8"))
pytestmark = [pytest.mark.e5, pytest.mark.skipif(not os.environ.get("BDC_E5_MODEL_DIR"), reason="no E5 model")]


def _host(tmp_path, monkeypatch, stub, notes=None):
    from conftest import SyntheticEnv

    env = SyntheticEnv(tmp_path / "hybrid-ingest").create(with_notes=0)
    for note in notes or CORPUS["notes"]:
        head = f"---\nid: {note['id']}\nlang: {note['lang']}\n---\n\n"
        (env.raw / f"{note['id']}.md").write_text(head + f"# {note['title']}\n\n{note['text']}\n", encoding="utf-8")
    env.write_config(qdrant_url=stub.url, vector_size=384)
    monkeypatch.setenv("BDC_TEST_WRITE_KEY", WRITE_KEY)
    monkeypatch.setenv("BDC_TEST_READONLY_KEY", READ_KEY)
    return env


def _cli(env, *args):
    return subprocess.run(
        [sys.executable, "-m", "bdc_memory", *args, "--config", str(env.config_path)],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src"), "BDC_E5_MODEL_DIR": os.environ["BDC_E5_MODEL_DIR"]},
        check=False,
    )


def test_ingest_hybrid_from_the_cli_then_incremental(tmp_path, monkeypatch):
    with StubQdrant() as stub:
        env = _host(tmp_path, monkeypatch, stub)
        first = _cli(env, "ingest", "--hybrid", "--json")
        assert first.returncode == 0, first.stderr
        report = json.loads(first.stdout)
        assert report["scanned"] == len(CORPUS["notes"])
        assert report["e5"]["indexed"] == len(CORPUS["notes"])

        cfg = env.cfg
        assert retrieval.load_e5_registry(cfg)["_meta"]["complete"] is True
        assert search.search(cfg, "Quelle est la longueur de la flûte ?").found

        second = json.loads(_cli(env, "ingest", "--hybrid", "--json").stdout)
        assert second["e5"]["indexed"] == 0 and second["e5"]["skipped"] == len(CORPUS["notes"])

        # a new note is indexed semantically by the same command, no builder call
        extra = {
            "id": "note-new-1",
            "lang": "fr",
            "title": "Conservation du grain",
            "text": "Le grain est stocké dans un silo ventilé, à l'abri de l'humidité.",
        }
        (env.raw / "note-new-1.md").write_text(
            f"---\nid: note-new-1\nlang: fr\n---\n\n# {extra['title']}\n\n{extra['text']}\n", encoding="utf-8"
        )
        third = json.loads(_cli(env, "ingest", "--hybrid", "--json").stdout)
        assert third["indexed"] == 1 and third["e5"]["indexed"] == 1

        hit = retrieval.hybrid_search(cfg, "Où conserver les céréales au sec ?")
        assert hit.found and hit.hits[0].note_id == "note-new-1"


def test_a_stale_note_is_excluded_before_reindexing(tmp_path, monkeypatch):
    with StubQdrant() as stub:
        env = _host(tmp_path, monkeypatch, stub)
        assert _cli(env, "ingest", "--hybrid").returncode == 0
        cfg = env.cfg
        records = retrieval.load_e5_registry(cfg)
        records["note-flute-3"]["status"] = "stale"
        retrieval.save_e5_registry(cfg, records)

        result = retrieval.hybrid_search(cfg, "Quelle est la longueur de la flûte ?")
        assert result.incomplete is True
        assert "note-flute-3" not in [hit.note_id for hit in result.hits]

        again = json.loads(_cli(env, "ingest", "--hybrid", "--json").stdout)
        assert again["e5"]["indexed"] == 1, "the stale note must be re-indexed"
        assert retrieval.hybrid_search(cfg, "Quelle est la longueur de la flûte ?").found


def test_pruning_removes_the_dense_entry_but_not_the_historical_one(tmp_path, monkeypatch):
    with StubQdrant() as stub:
        env = _host(tmp_path, monkeypatch, stub)
        _cli(env, "ingest", "--hybrid")
        cfg = env.cfg
        (env.raw / "note-flute-3.md").unlink()
        out = json.loads(_cli(env, "ingest", "--hybrid", "--json").stdout)
        assert out["pruned"] == 1 and out["e5"]["pruned"] == 1
        assert "note-flute-3" not in retrieval.load_e5_registry(cfg)
        assert "note-flute-3" not in registry.load(cfg.resolved(cfg.paths.registry))
