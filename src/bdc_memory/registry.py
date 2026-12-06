"""The registry: one JSON Lines record per note, keyed by id and content hash.

The registry is what makes ingestion incremental and resumable. A note whose
hash has not changed is skipped; a note whose hash changed is re-indexed from
scratch (old points removed first); a note that disappeared is pruned.

Written atomically, sorted by id, so the file is diffable in git and stable
across runs.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bdc_memory import __version__
from bdc_memory.vault import Note


class RegistryError(RuntimeError):
    """The registry cannot be read or written safely."""


@dataclass
class Record:
    note_id: str
    title: str
    lang: str
    path: str
    source: str
    sha256: str
    chunks: int
    embedding: str
    indexed_at: str
    extra: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        data = {
            "id": self.note_id,
            "title": self.title,
            "lang": self.lang,
            "path": self.path,
            "source": self.source,
            "sha256": self.sha256,
            "chunks": self.chunks,
            "embedding": self.embedding,
            "indexed_at": self.indexed_at,
            "tool_version": __version__,
        }
        data.update(self.extra)
        return data


def now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def load(path: Path) -> dict[str, dict[str, Any]]:
    """Load the registry; a missing file is an empty registry, a broken one is fatal."""
    if not path.is_file():
        return {}
    records: dict[str, dict[str, Any]] = {}
    try:
        with path.open("r", encoding="utf-8") as handle:
            for number, line in enumerate(handle, start=1):
                line = line.strip()
                if not line:
                    continue
                entry = json.loads(line)
                if not isinstance(entry, dict) or "id" not in entry:
                    raise RegistryError(f"{path}:{number}: record without an id")
                records[str(entry["id"])] = entry
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        raise RegistryError(f"cannot read registry {path}: {exc}") from exc
    return records


def write(path: Path, records: dict[str, dict[str, Any]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = "".join(
        json.dumps(records[key], sort_keys=True, ensure_ascii=False) + "\n"
        for key in sorted(records)
    )
    descriptor, temp_name = tempfile.mkstemp(dir=path.parent, prefix=".registry-", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    except OSError as exc:
        Path(temp_name).unlink(missing_ok=True)
        raise RegistryError(f"cannot write registry {path}: {exc}") from exc
    return path


def record_for(note: Note, *, path: str, source: str, chunks: int, embedding: str) -> Record:
    return Record(
        note_id=note.note_id,
        title=note.title,
        lang=note.lang,
        path=path,
        source=source,
        sha256=note.sha256,
        chunks=chunks,
        embedding=embedding,
        indexed_at=now(),
    )


def is_current(records: dict[str, dict[str, Any]], note: Note, embedding: str) -> bool:
    entry = records.get(note.note_id)
    return bool(
        entry
        and entry.get("sha256") == note.sha256
        and entry.get("embedding") == embedding
        and entry.get("chunks")
    )
