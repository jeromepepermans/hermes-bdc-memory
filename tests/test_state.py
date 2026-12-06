"""Manifest, ownership, drift and backups."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from bdc_memory import state


def test_manifest_roundtrip(synthetic_env):
    manifest = state.new_manifest(config_digest="sha256:abc")
    manifest["files"]["/tmp/x.toml"] = {"sha256": "0" * 64, "size": 1}
    path = state.save(synthetic_env.work_dir, manifest)
    assert path.is_file()
    loaded = state.load(synthetic_env.work_dir)
    assert loaded is not None
    assert loaded["config_digest"] == "sha256:abc"
    assert loaded["files"]["/tmp/x.toml"]["sha256"] == "0" * 64


def test_missing_manifest_is_not_an_error(bare_env):
    assert state.load(bare_env.work_dir) is None


def test_broken_manifest_is_refused(synthetic_env):
    synthetic_env.work_dir.mkdir(parents=True, exist_ok=True)
    state.manifest_path(synthetic_env.work_dir).write_text("{not json", encoding="utf-8")
    with pytest.raises(state.StateError):
        state.load(synthetic_env.work_dir)


def test_foreign_manifest_is_refused(synthetic_env):
    synthetic_env.work_dir.mkdir(parents=True, exist_ok=True)
    state.manifest_path(synthetic_env.work_dir).write_text(
        json.dumps({"tool": "something-else", "schema": 1}), encoding="utf-8"
    )
    with pytest.raises(state.StateError, match="not ours"):
        state.load(synthetic_env.work_dir)


def test_decide_matrix(tmp_path):
    target = tmp_path / "matrix" / "config.toml"
    target.parent.mkdir()
    manifest = state.new_manifest()

    assert state.decide(target, "a", None)[0] == state.CREATE

    target.write_text("hand written\n", encoding="utf-8")
    assert state.decide(target, "desired", None)[0] == state.REFUSE

    manifest["files"][str(target)] = {"sha256": state.sha256_text("hand written\n"), "size": 13}
    assert state.decide(target, "desired", manifest)[0] == state.UPDATE
    assert state.decide(target, "hand written\n", manifest)[0] == state.SKIP

    target.write_text("edited by a human\n", encoding="utf-8")
    assert state.decide(target, "desired", manifest)[0] == state.REFUSE


def test_an_identical_foreign_file_is_adopted_not_refused(tmp_path):
    target = tmp_path / "adopt" / "config.toml"
    target.parent.mkdir()
    target.write_text("desired\n", encoding="utf-8")
    action, reason = state.decide(target, "desired\n", None)
    assert action == state.ADOPT
    assert "without writing" in reason


def test_backup_copies_bytes_and_records_them(synthetic_env, tmp_path):
    first = tmp_path / "one.toml"
    second = tmp_path / "two.toml"
    first.write_text("alpha\n", encoding="utf-8")
    second.write_text("beta\n", encoding="utf-8")

    backup = state.create_backup(synthetic_env.work_dir, [first, second], reason="test")
    assert backup is not None
    assert backup.directory.is_dir()
    for source, copy in backup.files.items():
        assert Path(copy).read_bytes() == Path(source).read_bytes()

    pre = json.loads((backup.directory / "pre-state.json").read_text(encoding="utf-8"))
    assert pre["reason"] == "test"
    assert len(pre["files"]) == 2


def test_backup_with_nothing_to_copy_is_none(synthetic_env, tmp_path):
    assert state.create_backup(synthetic_env.work_dir, [tmp_path / "absent"], reason="test") is None


def test_backups_are_pruned(synthetic_env, tmp_path):
    target = tmp_path / "x.toml"
    target.write_text("x\n", encoding="utf-8")
    for _ in range(4):
        state.create_backup(synthetic_env.work_dir, [target], reason="test")
    assert len(list((synthetic_env.work_dir / "backup").iterdir())) == 4
    state.prune_backups(synthetic_env.work_dir, keep=2)
    assert len(list((synthetic_env.work_dir / "backup").iterdir())) == 2


def test_write_text_is_atomic_and_typed(synthetic_env):
    target = synthetic_env.root / "nested" / "config.toml"
    state.write_text(target, "value = 1\n")
    assert target.read_text(encoding="utf-8") == "value = 1\n"
    assert not list(target.parent.glob(".config.toml-*.tmp"))
    assert target.stat().st_mode & 0o777 == 0o640
