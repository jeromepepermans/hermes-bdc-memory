"""Documentation consistency: shipped features must not be described as future work."""

from __future__ import annotations

from conftest import ROOT

FUTURE_WORDING = (
    "milestone 3, together with a rehearsed restore",
    "arrivent au jalon 3",
    "will ship",
    "seront livr",
)


def test_no_shipped_command_is_announced_as_future_work():
    offenders = []
    for name in ("README.md", "README.fr.md", "docs/release-notes-0.3.0.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        for marker in FUTURE_WORDING:
            if marker in text:
                offenders.append(f"{name}: {marker!r}")
    assert not offenders, "a shipped feature is still described as planned:\n" + "\n".join(offenders)


def test_backup_sections_separate_generated_files_from_the_vault():
    english = (ROOT / "README.md").read_text(encoding="utf-8")
    french = (ROOT / "README.fr.md").read_text(encoding="utf-8")
    assert "Restore `vault/raw` with your tool of choice" in english
    assert "Restaurez `vault/raw` avec votre" in french
    for text in (english, french):
        assert "rollback" in text
        assert "ingest" in text


def test_the_scope_section_says_who_generates_and_which_vectors():
    english = (ROOT / "README.md").read_text(encoding="utf-8")
    french = (ROOT / "README.fr.md").read_text(encoding="utf-8")
    assert "Hermes generates the answer" in english
    assert "hashing-v1" in english and "not a neural embedding" in english
    assert "c'est Hermes qui génère la réponse" in french
    assert "pas un embedding neuronal" in french
