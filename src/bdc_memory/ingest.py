"""Ingestion: raw notes -> wiki -> registry -> Qdrant.

Properties, in the order they matter:

* **Incremental** — a note whose body hash and embedding are unchanged is skipped.
* **Resumable** — the registry is written after each note, so an interruption leaves
  a consistent state; re-running picks up where it stopped.
* **Idempotent** — re-running on an unchanged vault indexes nothing and rewrites no
  wiki file. Points are keyed by (note, chunk, hash), so the same note produces the
  same ids.
* **Derived, not authoritative** — the wiki is a copy of raw, the collection is a
  derived index; deleting either loses nothing that raw does not hold.
* **Pruning is explicit** — a note that disappears from raw has its points and its
  wiki file removed, but nothing under ``raw/`` is ever touched.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

from bdc_memory import dense_e5, qdrant, registry, state, vault
from bdc_memory.config import Config
from bdc_memory.embedding import embedder_for


class IngestError(RuntimeError):
    """Ingestion cannot run safely with this configuration or on this host."""


@dataclass
class IngestReport:
    collection: str = ""
    embedding: str = ""
    scanned: int = 0
    indexed: int = 0
    unchanged: int = 0
    pruned: int = 0
    chunks: int = 0
    duration_s: float = 0.0
    dry_run: bool = False
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    e5: dict[str, object] | None = None

    def as_dict(self) -> dict[str, object]:
        return {
            "collection": self.collection,
            "embedding": self.embedding,
            "scanned": self.scanned,
            "indexed": self.indexed,
            "unchanged": self.unchanged,
            "pruned": self.pruned,
            "chunks": self.chunks,
            "duration_s": round(self.duration_s, 3),
            "dry_run": self.dry_run,
            "errors": self.errors,
            "notes": self.notes,
            "e5": self.e5,
        }


def run(
    cfg: Config, *, dry_run: bool = False, prune: bool = True, hybrid: bool = False
) -> IngestReport:
    started = time.perf_counter()
    if cfg.index.vector_size <= 0:
        raise IngestError(
            "[index] vector_size is 0: the embedding dimension is not pinned, so nothing "
            "can be indexed. Set it to the model dimension (384 for hashing-v1)."
        )
    embedder = embedder_for(cfg)
    report = IngestReport(collection=cfg.qdrant.collection, embedding=embedder.name, dry_run=dry_run)

    raw_dir = cfg.resolved(cfg.paths.raw)
    wiki_dir = cfg.resolved(cfg.paths.wiki)
    registry_path = cfg.resolved(cfg.paths.registry)

    notes = vault.scan(raw_dir, cfg.intake.extensions)
    report.scanned = len(notes)
    records = registry.load(registry_path)

    client = qdrant.client_for(cfg, "write")
    if not dry_run:
        if not qdrant.key_present(cfg, "write"):
            raise IngestError(f"write credential {cfg.qdrant.write_key_env} is not set")
        if not client.health():
            raise IngestError(f"no Qdrant answers at {client.url}")
        spec = qdrant.spec_from_config(cfg)
        existing = client.get_collection(spec.name)
        if existing is None:
            client.ensure_collection(spec)
        elif not _matches(existing, spec):
            raise IngestError(
                f"collection {spec.name} exists with another dimension; refusing to mix vectors"
            )

    for note in notes:
        try:
            if registry.is_current(records, note, embedder.name) and (wiki_dir / f"{note.note_id}.md").is_file():
                report.unchanged += 1
                continue
            chunks = vault.chunk_text(note.body, cfg.index.chunk_size, cfg.index.chunk_overlap)
            points = [
                {
                    "id": client.point_id(note.note_id, chunk.index, note.sha256),
                    "vector": embedder.embed(f"{note.title}\n{chunk.text}"),
                    "payload": {
                        "note_id": note.note_id,
                        "title": note.title,
                        "lang": note.lang,
                        "path": f"{note.note_id}.md",
                        "chunk_index": chunk.index,
                        "start": chunk.start,
                        "end": chunk.end,
                        "sha256": note.sha256,
                    },
                }
                for chunk in chunks
            ]
            if not dry_run:
                client.delete_note(note.note_id)
                client.upsert(points)
                wiki_dir.mkdir(parents=True, exist_ok=True)
                state.write_text(wiki_dir / f"{note.note_id}.md", note.path.read_text(encoding="utf-8"))
                entry = registry.record_for(
                    note,
                    path=f"{note.note_id}.md",
                    source=str(note.path),
                    chunks=len(chunks),
                    embedding=embedder.name,
                )
                records[note.note_id] = entry.as_dict()
                registry.write(registry_path, records)  # resumable: after every note
            report.indexed += 1
            report.chunks += len(chunks)
            report.notes.append(note.note_id)
        except (vault.VaultError, qdrant.QdrantError, state.StateError, registry.RegistryError) as exc:
            report.errors.append(f"{note.note_id}: {exc}")

    if prune:
        for note_id in sorted(set(records) - {note.note_id for note in notes}):
            try:
                if not dry_run:
                    client.delete_note(note_id)
                    previous = records[note_id].get("path") or f"{note_id}.md"
                    target = (wiki_dir / Path(previous).name).resolve()
                    if target.is_file() and target.parent == wiki_dir.resolve():
                        target.unlink()
                    del records[note_id]
                    registry.write(registry_path, records)
                report.pruned += 1
            except (OSError, qdrant.QdrantError, registry.RegistryError) as exc:
                report.errors.append(f"prune {note_id}: {exc}")

    # Dense indexing is opt-in and runs only after the historical pass succeeded, so a
    # failure here never leaves the historical index half-written.
    if hybrid and not dry_run and not report.errors:
        from bdc_memory import retrieval

        try:
            report.e5 = retrieval.sync_e5_index(cfg, prune=prune)
        except (dense_e5.DenseUnavailable, qdrant.QdrantError) as exc:
            report.errors.append(f"e5: {exc}")

    report.duration_s = time.perf_counter() - started
    return report


def _matches(collection: dict, spec: qdrant.CollectionSpec) -> bool:
    size, distance = qdrant._vectors_config(collection)
    return size == spec.vector_size and distance.lower() == spec.distance.lower()


def render_text(report: IngestReport) -> str:
    lines = [
        f"hermes-bdc-memory ingest{' (dry run)' if report.dry_run else ''}",
        f"collection: {report.collection}  embedding: {report.embedding}",
        "",
        f"scanned {report.scanned}, indexed {report.indexed}, unchanged {report.unchanged}, "
        f"pruned {report.pruned}, chunks {report.chunks}",
        f"duration: {report.duration_s:.3f}s",
    ]
    for error in report.errors:
        lines.append(f"[error] {error}")
    if report.errors:
        lines.append("result: partial - the notes above were not indexed; re-run after fixing")
    else:
        lines.append("result: ok")
    return "\n".join(lines) + "\n"
