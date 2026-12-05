"""The licence must be declared identically in LICENSE, pyproject and the READMEs."""

from __future__ import annotations

import tomllib

from conftest import ROOT

HOLDER = "Jérôme Pepermans"
YEAR = "2026"


def test_license_file_is_the_standard_mit_text():
    text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert text.startswith("MIT License\n")
    assert f"Copyright (c) {YEAR} {HOLDER}" in text
    assert "Permission is hereby granted, free of charge" in text
    assert 'THE SOFTWARE IS PROVIDED "AS IS"' in text
    assert "WITHOUT WARRANTY OF ANY KIND" in text


def test_pyproject_declares_mit():
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert data["project"]["license"]["text"] == "MIT"
    assert "License :: OSI Approved :: MIT License" in data["project"]["classifiers"]


def test_readmes_point_at_the_license():
    for name in ("README.md", "README.fr.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "LICENSE" in text, name
        assert "MIT" in text, name
        assert "MIT is proposed" not in text, f"{name} still describes MIT as proposed"
        assert "MIT est proposée" not in text, f"{name} still describes MIT as proposed"


def test_skill_declares_mit():
    text = (ROOT / "skills" / "hermes-bdc-memory" / "SKILL.md").read_text(encoding="utf-8")
    assert "\nlicense: MIT\n" in text


def test_licensing_note_no_longer_says_pending():
    text = (ROOT / "docs" / "licensing.md").read_text(encoding="utf-8")
    assert "not applied" not in text
    assert "awaits the owner" not in text
