"""Configuration loading, validation and rendering."""

from __future__ import annotations

import pytest

from bdc_memory import config as config_mod


def test_defaults_are_usable_without_a_file():
    cfg = config_mod.load()
    assert cfg.qdrant.url.startswith("http://127.0.0.1:")
    assert cfg.qdrant.readonly_key_env != cfg.qdrant.write_key_env
    assert cfg.versions.qdrant_image_tag == ""
    assert cfg.source == ""


def test_file_overrides_and_tilde_expansion(synthetic_env):
    cfg = synthetic_env.cfg
    assert cfg.qdrant.collection == "test_notes"
    assert cfg.resolved(cfg.paths.vault) == synthetic_env.vault
    assert cfg.resolved(cfg.paths.vault).is_absolute()


def test_unknown_key_warns_but_loads(synthetic_env):
    synthetic_env.write_config(extra="")
    text = synthetic_env.config_path.read_text(encoding="utf-8")
    text = text.replace("[checks]", "unknown_key = 3\n\n[checks]")
    synthetic_env.config_path.write_text(text, encoding="utf-8")
    cfg = synthetic_env.cfg
    assert any("unknown_key" in warning for warning in cfg.warnings)


def test_bad_type_is_rejected(synthetic_env):
    text = synthetic_env.config_path.read_text(encoding="utf-8")
    synthetic_env.config_path.write_text(
        text.replace("hybrid_candidates = 5", 'hybrid_candidates = "five"'), encoding="utf-8"
    )
    with pytest.raises(config_mod.ConfigError):
        _ = synthetic_env.cfg


def test_missing_file_is_rejected(tmp_path):
    with pytest.raises(config_mod.ConfigError):
        config_mod.load(tmp_path / "absent.toml")


def test_shared_credential_variable_is_rejected(synthetic_env):
    text = synthetic_env.config_path.read_text(encoding="utf-8")
    synthetic_env.config_path.write_text(
        text.replace('write_key_env = "BDC_TEST_WRITE_KEY"', 'write_key_env = "BDC_TEST_READONLY_KEY"'),
        encoding="utf-8",
    )
    with pytest.raises(config_mod.ConfigError, match="read path must never be able to write"):
        _ = synthetic_env.cfg


def test_render_toml_roundtrip(synthetic_env):
    cfg = synthetic_env.cfg
    path = synthetic_env.root / "roundtrip.toml"
    path.write_text(config_mod.render_toml(cfg), encoding="utf-8")
    again = config_mod.load(path)
    for section in (
        "paths",
        "qdrant",
        "intake",
        "retrieval",
        "index",
        "serve",
        "versions",
        "checks",
    ):
        assert getattr(again, section) == getattr(cfg, section)
