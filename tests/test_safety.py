"""Clean-room guards: nothing private, nothing secret, everything synthetic.

Public checks only test *generic* shapes (tokens, private IP ranges, developer
home paths). Installation-specific strings live in an optional, gitignored
denylist that a maintainer keeps locally:

    tests/private_markers.local.txt   # one marker per line, never committed

CI runs the generic checks; a local run also applies the denylist when present.
"""

from __future__ import annotations

import json
import re

import pytest
from conftest import ROOT

TEXT_SUFFIXES = {
    ".md", ".py", ".toml", ".yml", ".yaml", ".json", ".txt", ".cfg", ".ini",
    ".gitignore", ".gitattributes", ".editorconfig", ".sh",
}

# Generic secret shapes: these have no owner-specific meaning.
SECRET_MARKERS = (
    "ghp_",
    "AKIA",
    "BEGIN RSA PRIVATE KEY",
    "BEGIN OPENSSH PRIVATE KEY",
    "BEGIN PRIVATE KEY",
)

# Any developer home directory leaked into a public file, whatever the user name.
LOCAL_PATH_RE = re.compile(r"/home/[a-z]|/Users/[A-Za-z]|[A-Z]:\\Users")

# RFC 1918 addresses: fixtures must never contain a real network layout.
PRIVATE_IP_RE = re.compile(
    r"\b(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b"
)

PRIVATE_MARKER_FILE = ROOT / "tests" / "private_markers.local.txt"

# Directories that never belong to the published tree.
SKIP_DIRS = {".git", "venv", "__pycache__", ".pytest_cache", ".ruff_cache", "node_modules"}

# Files whose whole job is to contain the detector patterns themselves.
SELF_REFERENTIAL = {
    "scripts/secret_scan.py",
    "tests/test_secret_scan.py",
    "tests/test_safety.py",
}


def iter_repo_text_files():
    for path in sorted(ROOT.rglob("*")):
        relative = path.relative_to(ROOT)
        skipped = any(part in SKIP_DIRS or part.startswith(".venv") for part in relative.parts)
        if skipped or not path.is_file():
            continue
        if relative.as_posix() in SELF_REFERENTIAL:
            continue
        if path == PRIVATE_MARKER_FILE:
            continue
        if path.suffix.lower() in TEXT_SUFFIXES or path.name in {".gitignore", ".gitattributes", ".editorconfig"}:
            yield path


def _offenders(check) -> list[str]:
    found: list[str] = []
    for path in iter_repo_text_files():
        text = path.read_text(encoding="utf-8", errors="replace")
        found.extend(f"{path.relative_to(ROOT)}: {item}" for item in check(text))
    return found


def test_no_secret_markers():
    offenders = _offenders(lambda text: [marker for marker in SECRET_MARKERS if marker in text])
    assert not offenders, "secret marker found:\n" + "\n".join(offenders)


def test_no_local_home_paths():
    def check(text: str) -> list[str]:
        hits = []
        for match in LOCAL_PATH_RE.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            hits.append(f"line {line}: local home path")
        return hits

    offenders = _offenders(check)
    assert not offenders, "developer path found:\n" + "\n".join(offenders)


def test_no_private_ip_addresses():
    def check(text: str) -> list[str]:
        hits = []
        for match in PRIVATE_IP_RE.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            hits.append(f"line {line}: private IP address")
        return hits

    offenders = _offenders(check)
    assert not offenders, "private IP found:\n" + "\n".join(offenders)


@pytest.mark.skipif(not PRIVATE_MARKER_FILE.is_file(), reason="local denylist not present")
def test_no_local_denylist_markers():
    markers = [
        line.strip()
        for line in PRIVATE_MARKER_FILE.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    ]
    assert markers, "the local denylist exists but is empty"
    offenders = _offenders(lambda text: [marker for marker in markers if marker in text])
    assert not offenders, "installation-specific marker found:\n" + "\n".join(offenders)


def test_every_text_file_is_utf8():
    for path in iter_repo_text_files():
        path.read_text(encoding="utf-8")


def test_no_environment_file_is_committed():
    assert not (ROOT / ".env").exists()
    assert not list(ROOT.glob("**/.env"))


def test_synthetic_corpus_is_marked_and_multilingual():
    corpus = ROOT / "fixtures" / "synthetic" / "corpus"
    notes = sorted(corpus.glob("*.md"))
    assert len(notes) >= 5
    languages = set()
    for note in notes:
        text = note.read_text(encoding="utf-8")
        assert "synthetic: true" in text, note.name
        assert "SYNTHETIC" in text, note.name
        for line in text.splitlines():
            if line.startswith("lang:"):
                languages.add(line.split(":", 1)[1].strip())
    assert {"fr", "en", "de", "es", "it"} <= languages


def test_retrieval_expectations_are_coherent():
    corpus = ROOT / "fixtures" / "synthetic" / "corpus"
    payload = json.loads((corpus.parent / "questions.json").read_text(encoding="utf-8"))
    assert payload["SYNTHETIC"] is True
    note_ids = set()
    for note in corpus.glob("*.md"):
        for line in note.read_text(encoding="utf-8").splitlines():
            if line.startswith("id:"):
                note_ids.add(line.split(":", 1)[1].strip())
    assert note_ids == {f"note-00{index}" for index in range(1, 7)}
    for case in payload["cases"]:
        if case["expect_answer"]:
            assert case["expected_note"] in note_ids
            assert case["expected_terms"], case["id"]
        else:
            assert case["expected_note"] is None
            assert case["expected_terms"] == []


def test_example_config_has_no_secrets():
    text = (ROOT / "config.example.toml").read_text(encoding="utf-8")
    for marker in ("ghp_", "AKIA", "password =", "api_key = "):
        assert marker not in text


def test_example_config_pins_a_real_tag():
    text = (ROOT / "config.example.toml").read_text(encoding="utf-8")
    assert 'qdrant_image_tag = "v1.20.3"' in text
    assert "latest" not in text
