"""apply: idempotence, ownership, backups, collection, approval."""

from __future__ import annotations

import json
import os

from conftest import ROOT, snapshot_tree
from stub_qdrant import READ_KEY, WRITE_KEY, StubQdrant

from bdc_memory import apply as apply_mod
from bdc_memory import plan as plan_mod
from bdc_memory import qdrant, state

PINNED_TAG = "v1.20.3-test"


def _cfg_with_stack(env):
    env.write_config(qdrant_tag=PINNED_TAG)
    return env.cfg


def test_first_apply_creates_layout_config_compose_and_manifest(synthetic_env):
    cfg = _cfg_with_stack(synthetic_env)
    outcome = apply_mod.run(cfg)
    assert outcome.exit_code == 0, outcome.refusals
    assert outcome.status == "applied"
    work = cfg.resolved(cfg.paths.work_dir)
    for name in ("config", "state", "state/qdrant", "corpus", "logs", "backup"):
        assert (work / name).is_dir(), name
    assert cfg.config_target.is_file()
    assert (work / "docker-compose.yml").is_file()
    manifest = state.load(work)
    assert manifest is not None
    assert str(cfg.config_target) in manifest["files"]
    assert manifest["config_digest"] == outcome.digest
    # the container was NOT started: apply only prepares the stack
    assert outcome.services is None


def test_second_apply_is_a_true_noop(synthetic_env):
    cfg = _cfg_with_stack(synthetic_env)
    first = apply_mod.run(cfg)
    assert first.status == "applied"
    work = cfg.resolved(cfg.paths.work_dir)
    manifest_before = state.manifest_path(work).read_bytes()
    config_before = cfg.config_target.read_bytes()

    second = apply_mod.run(cfg)
    assert second.status == "no-op"
    assert second.exit_code == 0
    assert second.created == [] and second.updated == []
    assert state.manifest_path(work).read_bytes() == manifest_before
    assert cfg.config_target.read_bytes() == config_before
    assert not second.backup


def test_a_foreign_file_is_refused_without_writing_anything(synthetic_env):
    cfg = _cfg_with_stack(synthetic_env)
    cfg.config_target.parent.mkdir(parents=True)
    cfg.config_target.write_text("# written by a human\n", encoding="utf-8")
    before = snapshot_tree(synthetic_env.root)

    outcome = apply_mod.run(cfg)
    assert outcome.exit_code == 3
    assert outcome.status == "refused"
    assert any("not created by" in refusal for refusal in outcome.refusals)
    assert snapshot_tree(synthetic_env.root) == before


def test_a_file_edited_after_apply_is_refused(synthetic_env):
    cfg = _cfg_with_stack(synthetic_env)
    assert apply_mod.run(cfg).status == "applied"
    cfg.config_target.write_text(cfg.config_target.read_text() + "\n# edited\n", encoding="utf-8")
    edited = cfg.config_target.read_bytes()

    outcome = apply_mod.run(cfg)
    assert outcome.exit_code == 3
    assert any("modified outside apply" in refusal for refusal in outcome.refusals)
    assert cfg.config_target.read_bytes() == edited


def test_apply_recovers_when_the_manifest_was_lost_after_a_write(synthetic_env):
    """A crash between the file write and the manifest save must not wedge the host."""
    cfg = _cfg_with_stack(synthetic_env)
    assert apply_mod.run(cfg).status == "applied"
    work = cfg.resolved(cfg.paths.work_dir)
    state.manifest_path(work).unlink()
    content = cfg.config_target.read_bytes()
    mtime = cfg.config_target.stat().st_mtime_ns

    recovered = apply_mod.run(cfg)
    assert recovered.exit_code == 0, recovered.refusals
    assert recovered.refusals == []
    assert str(cfg.config_target) in recovered.adopted
    assert cfg.config_target.read_bytes() == content
    assert cfg.config_target.stat().st_mtime_ns == mtime
    reloaded = state.load(work)
    assert reloaded is not None
    assert str(cfg.config_target) in reloaded["files"]


def test_a_hand_edited_file_is_still_refused_after_manifest_loss(synthetic_env):
    cfg = _cfg_with_stack(synthetic_env)
    assert apply_mod.run(cfg).status == "applied"
    work = cfg.resolved(cfg.paths.work_dir)
    state.manifest_path(work).unlink()
    cfg.config_target.write_text("# edited by hand\n", encoding="utf-8")

    refused = apply_mod.run(cfg)
    assert refused.exit_code == 3
    assert any("not created by" in refusal for refusal in refused.refusals)


def test_stale_approval_digest_is_refused(synthetic_env):
    cfg = _cfg_with_stack(synthetic_env)
    outcome = apply_mod.run(cfg, approve="sha256:" + "0" * 64)
    assert outcome.exit_code == 3
    assert any("digest" in refusal for refusal in outcome.refusals)
    assert not cfg.config_target.exists()


def test_starting_services_requires_the_digest(synthetic_env):
    cfg = _cfg_with_stack(synthetic_env)
    calls: list[list[str]] = []
    outcome = apply_mod.run(cfg, start_services=True, runner=lambda cmd: (calls.append(cmd), (0, ""))[1])
    assert outcome.exit_code == 3
    assert calls == []


def test_start_services_with_matching_digest_calls_the_runner(synthetic_env):
    cfg = _cfg_with_stack(synthetic_env)
    digest = plan_mod.build(cfg).digest
    calls: list[list[str]] = []
    outcome = apply_mod.run(
        cfg, approve=digest, start_services=True, runner=lambda cmd: (calls.append(cmd), (0, "started"))[1]
    )
    assert outcome.exit_code == 0, outcome.refusals
    assert outcome.services == {"started": True, "command": "docker compose up -d"}
    compose = str(cfg.resolved(cfg.paths.work_dir) / "docker-compose.yml")
    assert calls and calls[0][:4] == ["docker", "compose", "-f", compose]


def test_compose_file_binds_loopback_only(synthetic_env):
    cfg = _cfg_with_stack(synthetic_env)
    apply_mod.run(cfg)
    compose = (cfg.resolved(cfg.paths.work_dir) / "docker-compose.yml").read_text(encoding="utf-8")
    assert '"127.0.0.1:6333:6333"' in compose
    assert PINNED_TAG in compose


def test_collection_is_created_against_qdrant_and_recorded(synthetic_env, monkeypatch):
    with StubQdrant() as stub:
        synthetic_env.write_config(qdrant_url=stub.url, vector_size=8, embedding_model="synthetic-model")
        monkeypatch.setenv("BDC_TEST_WRITE_KEY", WRITE_KEY)
        monkeypatch.setenv("BDC_TEST_READONLY_KEY", READ_KEY)
        cfg = synthetic_env.cfg

        outcome = apply_mod.run(cfg)
        assert outcome.exit_code == 0, outcome.refusals
        assert "notes" in stub.collections or cfg.qdrant.collection in stub.collections
        assert outcome.collection is not None
        assert outcome.collection["vector_size"] == 8

        manifest = state.load(cfg.resolved(cfg.paths.work_dir))
        assert manifest is not None and manifest["collection"]["name"] == cfg.qdrant.collection

        second = apply_mod.run(cfg)
        assert second.status == "no-op"
        assert second.collection is None


def test_collection_mismatch_is_refused_before_any_write(synthetic_env, monkeypatch):
    with StubQdrant() as stub:
        writer = qdrant.Client(stub.url, WRITE_KEY)
        writer.ensure_collection(qdrant.CollectionSpec("test_notes", 4))
        synthetic_env.write_config(qdrant_url=stub.url, vector_size=8)
        monkeypatch.setenv("BDC_TEST_WRITE_KEY", WRITE_KEY)
        cfg = synthetic_env.cfg

        outcome = apply_mod.run(cfg)
        assert outcome.exit_code == 3
        assert any("mismatch" in refusal or "size=4" in refusal for refusal in outcome.refusals)
        assert not cfg.config_target.exists()


def test_collection_is_deferred_when_no_vector_size_is_pinned(synthetic_env):
    cfg = _cfg_with_stack(synthetic_env)
    outcome = apply_mod.run(cfg)
    assert outcome.exit_code == 0
    assert outcome.status == "applied"
    assert any(item.component == "collection" for item in outcome.deferred)
    assert outcome.collection is None


def test_collection_is_deferred_when_qdrant_is_down_then_recovered(synthetic_env, monkeypatch):
    synthetic_env.write_config(qdrant_tag=PINNED_TAG, vector_size=8)
    cfg = synthetic_env.cfg
    monkeypatch.setenv("BDC_TEST_WRITE_KEY", WRITE_KEY)

    first = apply_mod.run(cfg)
    assert any("no Qdrant answers" in item.reason for item in first.deferred)
    assert first.collection is None

    with StubQdrant() as stub:
        synthetic_env.write_config(qdrant_url=stub.url, qdrant_tag=PINNED_TAG, vector_size=8)
        recovered = apply_mod.run(synthetic_env.cfg)
        assert recovered.exit_code == 0, recovered.refusals
        assert recovered.collection is not None
        assert any(path.endswith("config.toml") for path in recovered.updated)


def test_missing_write_key_defers_the_collection(synthetic_env, monkeypatch):
    synthetic_env.write_config(vector_size=8)
    monkeypatch.delenv("BDC_TEST_WRITE_KEY", raising=False)
    outcome = apply_mod.run(synthetic_env.cfg)
    assert outcome.exit_code == 0
    assert any("write credential" in item.reason for item in outcome.deferred)


def test_a_backup_is_written_before_an_update(synthetic_env):
    cfg = _cfg_with_stack(synthetic_env)
    apply_mod.run(cfg)
    # change the configuration: the generated config file must be backed up first
    synthetic_env.write_config(qdrant_tag=PINNED_TAG, port=8801)
    outcome = apply_mod.run(synthetic_env.cfg)
    assert outcome.updated
    assert outcome.backup is not None
    backup_dir = cfg.resolved(cfg.paths.work_dir) / "backup"
    generated = list(backup_dir.iterdir())
    assert generated
    copies = list((generated[0] / "files").iterdir())
    assert copies
    assert "8801" in synthetic_env.config_path.read_text()
    assert "8801" not in copies[0].read_text(encoding="utf-8")


def test_apply_does_not_touch_paths_outside_the_work_dir(synthetic_env):
    cfg = _cfg_with_stack(synthetic_env)
    before = snapshot_tree(synthetic_env.root)
    apply_mod.run(cfg)
    after = snapshot_tree(synthetic_env.root)
    allowed = {
        str(cfg.config_target),
        str(cfg.resolved(cfg.paths.work_dir) / "docker-compose.yml"),
        str(state.manifest_path(cfg.resolved(cfg.paths.work_dir))),
    }
    added = set(after) - set(before)
    assert added <= allowed, added - allowed


def test_cli_apply_json_contract(synthetic_env):
    import subprocess
    import sys

    synthetic_env.write_config(qdrant_tag=PINNED_TAG)
    proc = subprocess.run(
        [sys.executable, "-m", "bdc_memory", "apply", "--config", str(synthetic_env.config_path), "--json"],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["command"] == "apply"
    assert payload["status"] == "applied"
    assert payload["digest"].startswith("sha256:")


def test_cli_exit_code_four_on_hard_failure(synthetic_env, monkeypatch):
    """A reachable Qdrant that refuses the write is a partial apply, not a success."""
    import subprocess
    import sys

    with StubQdrant() as stub:
        synthetic_env.write_config(qdrant_url=stub.url, vector_size=8)
        monkeypatch.setenv("BDC_TEST_WRITE_KEY", "wrong-key")
        proc = subprocess.run(
            [sys.executable, "-m", "bdc_memory", "apply", "--config", str(synthetic_env.config_path)],
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
            check=False,
        )
        assert proc.returncode == 4, proc.stdout + proc.stderr
