"""Note identity, frontmatter and deterministic chunking."""

from __future__ import annotations

import pytest
from conftest import ROOT

from bdc_memory import vault


def test_frontmatter_is_parsed_without_touching_the_body():
    front, body = vault.split_frontmatter("---\nid: x\nlang: fr\ntags: [a, b]\n---\n\n# Title\n\ntext\n")
    assert front["id"] == "x"
    assert front["tags"] == ("a", "b")
    assert body.startswith("# Title")


def test_note_identity_falls_back_to_the_filename(tmp_path):
    note_path = tmp_path / "note-042.md"
    note_path.write_text("# Sans frontmatter\n\ncorps\n", encoding="utf-8")
    note = vault.load_note(note_path)
    assert note.note_id == "note-042"
    assert note.title == "Sans frontmatter"
    assert note.lang == "und"


def test_chunk_offsets_slice_the_original_body():
    body = "\n\n".join(f"paragraph {index} " + "mot " * 40 for index in range(6))
    chunks = vault.chunk_text(body, 200, 20)
    assert len(chunks) > 1
    for chunk in chunks:
        assert body[chunk.start : chunk.end] == chunk.text
    assert chunks[0].start == 0
    assert chunks[-1].end == len(body)


def test_chunking_is_deterministic():
    body = "a " * 500
    first = vault.chunk_text(body, 300, 30)
    second = vault.chunk_text(body, 300, 30)
    assert [(c.start, c.end) for c in first] == [(c.start, c.end) for c in second]


def test_duplicate_ids_are_rejected(tmp_path):
    (tmp_path / "one.md").write_text("---\nid: same\n---\n\nA\n", encoding="utf-8")
    (tmp_path / "two.md").write_text("---\nid: same\n---\n\nB\n", encoding="utf-8")
    with pytest.raises(vault.VaultError, match="duplicate note id"):
        vault.scan(tmp_path, (".md",))


def test_the_synthetic_corpus_parses():
    notes = vault.scan(ROOT / "fixtures" / "synthetic" / "corpus", (".md",))
    assert len(notes) == 6
    assert {note.note_id for note in notes} == {f"note-00{i}" for i in range(1, 7)}
    assert all(note.body.strip() for note in notes)
