"""Operator workflows: a fresh vault, a restart, a rollback, and the raw intake contract."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from contextlib import contextmanager

from conftest import ROOT, SyntheticEnv
from stub_qdrant import READ_KEY, WRITE_KEY, StubQdrant

from bdc_memory import ingest, registry, search, verify


@contextmanager
def _env(tmp_path, monkeypatch, *, notes: list[str] | None = None):
    """A synthetic host whose Qdrant stub stays alive for the whole test."""
    env = SyntheticEnv(tmp_path / "host").create(with_notes=0)
    with StubQdrant() as stub:
        env.write_config(qdrant_url=stub.url, vector_size=384)
        monkeypatch.setenv("BDC_TEST_WRITE_KEY", WRITE_KEY)
        monkeypatch.setenv("BDC_TEST_READONLY_KEY", READ_KEY)
        for name in notes or []:
            shutil.copy2(ROOT / "fixtures" / "synthetic" / "corpus" / name, env.raw / name)
        yield env, stub, env.cfg


def test_a_fresh_vault_starts_empty_then_grows(tmp_path, monkeypatch):
    with _env(tmp_path, monkeypatch) as (env, _stub, cfg):
        first = ingest.run(cfg)
        assert first.indexed == 0 and first.scanned == 0

        report = verify.run(cfg)
        assert not report.ok, "an empty registry must not verify"
        assert any(check.name == "registry" and not check.ok for check in report.checks)

        shutil.copy2(
            ROOT / "fixtures" / "synthetic" / "corpus" / "001-fr-atelier-flute.md",
            env.raw / "001-fr-atelier-flute.md",
        )
        second = ingest.run(cfg)
        assert second.indexed == 1
        assert "note-001" in registry.load(cfg.resolved(cfg.paths.registry))

        result = search.search(cfg, "longueur totale de la flute Mireille")
        assert result.found and result.hits[0].note_id == "note-001"


def test_the_raw_intake_contract_is_a_file_drop(tmp_path, monkeypatch):
    """What "Scrib writes into raw/" means in practice: markdown files appearing there."""
    with _env(tmp_path, monkeypatch) as (env, _stub, cfg):
        (env.raw / "note-manual.md").write_text(
            "---\nid: note-manual\nlang: fr\ntitle: Note déposée à la main\n---\n\n"
            "# Note déposée à la main\n\nLe mot de passe du coffre est INVENTÉ.\n",
            encoding="utf-8",
        )
        (env.raw / "ignored.bin").write_bytes(b"\x00\x01not a note")
        report = ingest.run(cfg)
        assert report.indexed == 1, "a dropped .md file is ingested, a binary file is ignored"
        assert "note-manual" in registry.load(cfg.resolved(cfg.paths.registry))

        # the same drop twice changes nothing: that is the Scrib retry case
        again = ingest.run(cfg)
        assert again.indexed == 0 and again.unchanged == 1


def test_rollback_works_from_a_new_process(synthetic_env):
    """A restart must not change the answer: state lives on disk, not in memory."""
    synthetic_env.write_config(qdrant_tag="v1.20.3-test")
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}

    def cli(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-m", "bdc_memory", *args, "--config", str(synthetic_env.config_path)],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )

    assert cli("apply").returncode == 0
    original = synthetic_env.cfg.config_target.read_bytes()

    synthetic_env.write_config(qdrant_tag="v1.20.3-test", port=8801)
    assert cli("apply").returncode == 0
    assert b"8801" in synthetic_env.cfg.config_target.read_bytes()

    rolled = cli("rollback")
    assert rolled.returncode == 0, rolled.stdout + rolled.stderr
    assert synthetic_env.cfg.config_target.read_bytes() == original
    assert b"8801" not in synthetic_env.cfg.config_target.read_bytes()
