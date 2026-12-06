"""Migration from a real v0.3.0 installation.

The old index here is built by **the published 0.3.0 code**, in its own virtualenv,
not by the current tree under a different name. Then the new code adds the dense
index beside it, and the rollback is checked against bytes the old code wrote.
"""

from __future__ import annotations

import json
import os
import subprocess
import venv

import pytest
from conftest import ROOT
from stub_qdrant import READ_KEY, WRITE_KEY, StubQdrant

from bdc_memory import registry, retrieval, search

pytestmark = pytest.mark.migration

TAG = "v0.3.0"
CORPUS = json.loads((ROOT / "fixtures" / "synthetic" / "parity" / "corpus.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def legacy_env(tmp_path_factory):
    """A virtualenv with the published 0.3.0, installed from its tag."""
    if not os.environ.get("BDC_MIGRATION"):
        pytest.skip("set BDC_MIGRATION=1 to run the v0.3.0 migration (needs network)")
    root = tmp_path_factory.mktemp("legacy")
    target = root / "venv"
    venv.create(target, with_pip=True)
    install = subprocess.run(
        [str(target / "bin" / "pip"), "install", "-q", f"git+https://github.com/jeromepepermans/hermes-bdc-memory@{TAG}"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert install.returncode == 0, install.stderr[-800:]
    version = subprocess.run(
        [str(target / "bin" / "hermes-bdc-memory"), "--version"], capture_output=True, text=True, check=False
    )
    assert "0.3.0" in version.stdout, version.stdout
    return target / "bin" / "hermes-bdc-memory"


def _host(tmp_path):
    from conftest import SyntheticEnv

    env = SyntheticEnv(tmp_path / "migration").create(with_notes=0)
    for note in CORPUS["notes"]:
        head = f"---\nid: {note['id']}\nlang: {note['lang']}\n---\n\n"
        (env.raw / f"{note['id']}.md").write_text(head + f"# {note['title']}\n\n{note['text']}\n", encoding="utf-8")
    return env


def test_the_old_index_is_built_by_the_old_code_then_upgraded_and_rolled_back(legacy_env, tmp_path, monkeypatch):
    with StubQdrant() as stub:
        env = _host(tmp_path)
        env.write_config(qdrant_url=stub.url, vector_size=384)
        monkeypatch.setenv("BDC_TEST_WRITE_KEY", WRITE_KEY)
        monkeypatch.setenv("BDC_TEST_READONLY_KEY", READ_KEY)
        cfg = env.cfg

        # 1. the published 0.3.0 ingests and writes its own registry
        run = subprocess.run(
            [str(legacy_env), "ingest", "--config", str(env.config_path)],
            capture_output=True,
            text=True,
            env={**os.environ, "BDC_TEST_WRITE_KEY": WRITE_KEY},
            check=False,
        )
        assert run.returncode == 0, run.stdout + run.stderr
        old_registry = cfg.resolved(cfg.paths.registry)
        assert old_registry.is_file(), "v0.3.0 must have written its registry"
        old_bytes = old_registry.read_bytes()
        old_points = len(stub.points.get(cfg.qdrant.collection, {}))
        assert old_points > 0, "v0.3.0 must have written points into the historical collection"
        old_records = registry.load(old_registry)
        assert len(old_records) == len(CORPUS["notes"])

        # 2. the candidate adds the dense index beside it
        built = retrieval.build_e5_index(cfg)
        assert built["collection"].endswith("_e5")
        assert old_registry.read_bytes() == old_bytes, "the historical registry must not be rewritten"
        assert len(stub.points[cfg.qdrant.collection]) == old_points

        # 3. both modes answer, then the rollback removes only the dense side
        assert search.search(cfg, "Quelle est la longueur de la flûte ?").found
        paraphrase = "Comment s'assurer qu'on ne lit jamais un enregistrement à moitié terminé ?"
        assert retrieval.hybrid_search(cfg, paraphrase).found

        dropped = retrieval.drop_e5_index(cfg)
        assert dropped["collection_deleted"] and dropped["registry_removed"]
        assert old_registry.read_bytes() == old_bytes
        assert len(stub.points[cfg.qdrant.collection]) == old_points
        assert search.search(cfg, "Quelle est la longueur de la flûte ?").found
