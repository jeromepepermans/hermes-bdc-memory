"""restore and rollback: put the bytes back, never erase, never guess."""

from __future__ import annotations

from bdc_memory import apply as apply_mod
from bdc_memory import state

PINNED_TAG = "v1.20.3-test"


def _applied(synthetic_env):
    synthetic_env.write_config(qdrant_tag=PINNED_TAG)
    assert apply_mod.run(synthetic_env.cfg).status == "applied"
    return synthetic_env.cfg


def test_rollback_restores_the_previous_configuration(synthetic_env):
    cfg = _applied(synthetic_env)
    original = cfg.config_target.read_bytes()

    synthetic_env.write_config(qdrant_tag=PINNED_TAG, port=8801)
    updated = apply_mod.run(synthetic_env.cfg)
    assert updated.updated
    assert b"8801" in cfg.config_target.read_bytes()

    backups = state.list_backups(cfg.resolved(cfg.paths.work_dir))
    assert backups
    work = cfg.resolved(cfg.paths.work_dir)
    report = state.restore_backup(backups[0], work, state.load(work))
    assert report.ok, report.as_dict()
    assert cfg.config_target.read_bytes() == original


def test_restore_refuses_a_file_changed_since_apply(synthetic_env):
    cfg = _applied(synthetic_env)
    synthetic_env.write_config(qdrant_tag=PINNED_TAG, port=8801)
    apply_mod.run(synthetic_env.cfg)
    cfg.config_target.write_text("# edited by hand\n", encoding="utf-8")
    edited = cfg.config_target.read_bytes()

    work = cfg.resolved(cfg.paths.work_dir)
    backups = state.list_backups(work)
    report = state.restore_backup(backups[0], work, state.load(work))
    assert not report.ok
    assert any("changed since apply" in refusal for refusal in report.refused)
    assert cfg.config_target.read_bytes() == edited


def test_restore_is_idempotent(synthetic_env):
    cfg = _applied(synthetic_env)
    synthetic_env.write_config(qdrant_tag=PINNED_TAG, port=8801)
    apply_mod.run(synthetic_env.cfg)
    work = cfg.resolved(cfg.paths.work_dir)
    backup = state.list_backups(work)[0]

    first = state.restore_backup(backup, work, state.load(work))
    second = state.restore_backup(backup, work, state.load(work))
    assert first.restored
    assert second.skipped and not second.restored


def test_restore_never_creates_a_file_it_cannot_verify(synthetic_env):
    cfg = _applied(synthetic_env)
    work = cfg.resolved(cfg.paths.work_dir)
    namespace = state
    synthetic_env.write_config(qdrant_tag=PINNED_TAG, port=8801)
    apply_mod.run(synthetic_env.cfg)
    backup = state.list_backups(work)[0]

    # Remove the manifest: the restore cannot prove the current file is ours.
    state.manifest_path(work).unlink()
    report = namespace.restore_backup(backup, work, None)
    assert report.refused
    assert not report.restored
