"""Markdown notes: frontmatter, identity, and deterministic chunking.

The vault is the source of truth. Everything here is pure: given the same bytes
it produces the same note, the same hash and the same chunks, which is what makes
ingestion idempotent and resumable.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

FRONTMATTER_DELIMITER = "---"


class VaultError(RuntimeError):
    """A note cannot be read or parsed unambiguously."""


@dataclass(frozen=True)
class Chunk:
    index: int
    start: int
    end: int
    text: str


@dataclass(frozen=True)
class Note:
    note_id: str
    title: str
    lang: str
    tags: tuple[str, ...]
    path: Path
    body: str
    sha256: str
    frontmatter: dict[str, Any] = field(default_factory=dict)

    @property
    def rel_path(self) -> str:
        return self.path.name


def split_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """Parse the small YAML subset used by notes: ``key: value`` and ``[a, b]``."""
    if not text.startswith(FRONTMATTER_DELIMITER):
        return {}, text
    end = text.find("\n" + FRONTMATTER_DELIMITER, len(FRONTMATTER_DELIMITER))
    if end == -1:
        return {}, text
    block = text[len(FRONTMATTER_DELIMITER) : end]
    body = text[end + len(FRONTMATTER_DELIMITER) + 1 :].lstrip("\n")
    data: dict[str, Any] = {}
    for line in block.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, separator, value = line.partition(":")
        if not separator:
            continue
        value = value.strip()
        if value.startswith("[") and value.endswith("]"):
            data[key.strip()] = tuple(item.strip() for item in value[1:-1].split(",") if item.strip())
        else:
            data[key.strip()] = value.strip('"').strip("'")
    return data, body


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_note(path: Path) -> Note:
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise VaultError(f"cannot read {path}: {exc}") from exc
    frontmatter, body = split_frontmatter(raw)
    note_id = str(frontmatter.get("id") or path.stem)
    title = str(frontmatter.get("title") or _first_heading(body) or note_id)
    lang = str(frontmatter.get("lang") or "und")
    tags = frontmatter.get("tags") or ()
    if isinstance(tags, str):
        tags = tuple(part.strip() for part in tags.split(",") if part.strip())
    return Note(
        note_id=note_id,
        title=title,
        lang=lang,
        tags=tuple(tags),
        path=path,
        body=body,
        sha256=sha256_text(body),
        frontmatter=frontmatter,
    )


def _first_heading(body: str) -> str:
    for line in body.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            return stripped.lstrip("#").strip()
        if stripped:
            return ""
    return ""


def scan(root: Path, extensions: tuple[str, ...]) -> list[Note]:
    """Every note under ``root``, sorted by path, duplicates rejected by id."""
    if not root.is_dir():
        return []
    notes: dict[str, Note] = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in extensions:
            continue
        note = load_note(path)
        if note.note_id in notes:
            raise VaultError(
                f"duplicate note id {note.note_id!r}: {notes[note.note_id].path} and {path}"
            )
        notes[note.note_id] = note
    return [notes[key] for key in sorted(notes)]


def chunk_text(body: str, size: int, overlap: int) -> list[Chunk]:
    """Fixed-size windows snapped to whitespace, with exact offsets.

    Deterministic: same body, same size, same chunks. Offsets let retrieval return
    the exact source slice instead of a copy stored in the vector database.
    """
    if size <= 0:
        raise VaultError("chunk size must be positive")
    overlap = max(0, min(overlap, size // 2))
    chunks: list[Chunk] = []
    start = 0
    length = len(body)
    while start < length:
        end = min(start + size, length)
        if end < length:
            boundary = body.rfind("\n", start + size // 2, end)
            if boundary == -1:
                boundary = body.rfind(" ", start + size // 2, end)
            if boundary > start:
                end = boundary
        text = body[start:end]
        if text.strip():
            chunks.append(Chunk(index=len(chunks), start=start, end=end, text=text))
        if end >= length:
            break
        start = max(end - overlap, start + 1)
    return chunks


def snippet(body: str, start: int, end: int, width: int = 240) -> str:
    text = body[start:end].strip()
    if len(text) <= width:
        return text
    cut = text.rfind(" ", 0, width)
    return (text[: cut if cut > 0 else width] + "…").strip()
