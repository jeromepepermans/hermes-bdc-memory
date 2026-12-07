"""Hybrid retrieval with a separate E5 index — the existing path is untouched.

Design, in the order it matters:

* **A distinct collection and a distinct registry.** The E5 index lives in
  ``<collection>_e5`` with its own ``*.e5.jsonl`` registry. ``ingest`` and
  ``search`` keep writing and reading exactly what they did before, so a 0.3.0
  installation can gain the dense path, compare it, and remove it with
  ``drop_e5_index`` without a migration and without touching its own index.
* **Fusion per chunk, then grouping.** BM25 and dense both rank *chunks* keyed
  ``<note_id>#<index>``; RRF (k=60) fuses those keys, and only then are chunks
  grouped by note, keeping at most two per note. Fusing at document level was the
  mistake the private engine shows: when the branches return disjoint chunks, every
  document gets 1/61 and the ranking collapses.
* **Exact references bypass the fusion.** A literal identifier is evidence, not a
  similarity: it enters as its own ranked list with a strong weight.
* **Abstention is explicit.** No exact hit, no BM25 term, and a best cosine below
  the threshold means ``found = false`` — with the reason in the result.
"""

from __future__ import annotations

import functools
import json
import os
from dataclasses import dataclass
from pathlib import Path

from bdc_memory import bm25, dense_e5, exact, fusion, qdrant, vault
from bdc_memory.config import Config
from bdc_memory.search import Hit, SearchResult

E5_SUFFIX = "_e5"
REGISTRY_SUFFIX = ".e5.jsonl"
# Calibrated on the synthetic contrastive corpus: unrelated passages sat at 0.73-0.75,
# genuine paraphrases at 0.85-0.87. It is a property of this corpus, not a universal rule.
DENSE_ABSTENTION = 0.80
E5_DIMENSIONS = 384
RRF_WEIGHTS = (1.2, 1.0, 0.8)  # dense, bm25, exact


def e5_collection(cfg: Config) -> str:
    return cfg.qdrant.collection + E5_SUFFIX


def e5_registry(cfg: Config) -> Path:
    path = cfg.resolved(cfg.paths.registry)
    return path.with_name(path.stem + REGISTRY_SUFFIX)


def _manifest() -> dense_e5.ModelManifest:
    return dense_e5.default_manifest()


@functools.lru_cache(maxsize=2)
def _embedder() -> dense_e5.E5Embedder:
    """Load the ONNX session once. Rebuilding it per query cost ~2.6 s of latency."""
    directory = os.environ.get("BDC_E5_MODEL_DIR")
    if not directory:
        raise dense_e5.DenseUnavailable(
            "BDC_E5_MODEL_DIR is not set; run python3 scripts/fetch_e5.py --into <dir>"
        )
    return dense_e5.load(Path(directory), _manifest())


@dataclass
class Chunk:
    key: str
    note_id: str
    index: int
    start: int
    end: int
    text: str


def chunks_of(cfg: Config) -> tuple[list[Chunk], dict[str, vault.Note]]:
    notes = vault.scan(cfg.resolved(cfg.paths.raw), cfg.intake.extensions)
    chunks: list[Chunk] = []
    by_id = {note.note_id: note for note in notes}
    for note in notes:
        for chunk in vault.chunk_text(note.body, cfg.index.chunk_size, cfg.index.chunk_overlap):
            chunks.append(
                Chunk(
                    key=f"{note.note_id}#{chunk.index}",
                    note_id=note.note_id,
                    index=chunk.index,
                    start=chunk.start,
                    end=chunk.end,
                    text=chunk.text,
                )
            )
    return chunks, by_id


def load_e5_registry(cfg: Config) -> dict[str, dict]:
    """The dense registry: one record per note plus a ``_meta`` line."""
    path = e5_registry(cfg)
    if not path.is_file():
        return {}
    records: dict[str, dict] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        entry = json.loads(line)
        records[entry.get("id") or "_meta"] = entry
    return records


def save_e5_registry(cfg: Config, records: dict[str, dict]) -> None:
    import tempfile

    path = e5_registry(cfg)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = "".join(
        json.dumps(records[key], ensure_ascii=False, sort_keys=True) + "\n" for key in sorted(records)
    )
    descriptor, temp = tempfile.mkstemp(dir=path.parent, prefix=".e5-", suffix=".tmp")
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp, path)


def sync_e5_index(cfg: Config, *, prune: bool = True, batch_size: int = 32) -> dict[str, object]:
    """Incremental dense index: skip unchanged notes, purge removed ones.

    Order matters and is the whole point: a note is marked ``stale`` **and the registry
    flushed** before its points are deleted or replaced. An interruption therefore
    leaves a record that says "do not trust this note", which a later run (or a purge)
    can act on — even if the raw file is restored to its previous version.
    """
    embedder = _embedder()
    chunks_by_note: dict[str, list[Chunk]] = {}
    notes: dict[str, vault.Note] = {}
    for note in vault.scan(cfg.resolved(cfg.paths.raw), cfg.intake.extensions):
        notes[note.note_id] = note
        chunks_by_note[note.note_id] = [
            Chunk(
                key=f"{note.note_id}#{raw_chunk.index}",
                note_id=note.note_id,
                index=raw_chunk.index,
                start=raw_chunk.start,
                end=raw_chunk.end,
                text=raw_chunk.text,
            )
            for raw_chunk in vault.chunk_text(
                note.body, cfg.index.chunk_size, cfg.index.chunk_overlap
            )
        ]

    records = load_e5_registry(cfg)
    client = qdrant.Client(
        cfg.qdrant.url,
        os.environ.get(cfg.qdrant.write_key_env),
        cfg.checks.http_timeout_seconds,
        e5_collection(cfg),
    )
    state = client.ensure_collection(qdrant.CollectionSpec(e5_collection(cfg), E5_DIMENSIONS, "Cosine"))
    if state.status == "mismatch":
        raise dense_e5.DenseUnavailable(
            f"collection {e5_collection(cfg)} exists with another dimension; refusing to mix vectors"
        )
    if state.status == "created":
        # A recreated collection has no points: every entry must be re-indexed, and that
        # decision is written durably before anything else.
        records = load_e5_registry(cfg)
        for key, entry in records.items():
            if key != "_meta":
                entry["status"] = "stale"
        if records:
            save_e5_registry(cfg, records)

    indexed = skipped = pruned = chunks_written = 0
    for note_id, note in notes.items():
        entry = records.get(note_id) or {}
        current = (
            entry.get("status") == "current"
            and entry.get("sha256") == note.sha256
            and entry.get("chunk_size") == cfg.index.chunk_size
            and entry.get("chunk_overlap") == cfg.index.chunk_overlap
            and entry.get("embedding") == embedder.name
        )
        if current:
            skipped += 1
            continue

        records[note_id] = {**entry, "id": note_id, "status": "stale", "stale_at": _now()}
        save_e5_registry(cfg, records)  # before any deletion: resumable from here
        client.delete_note(note_id)

        chunks = chunks_by_note[note_id]
        points = []
        for start in range(0, len(chunks), batch_size):
            batch = chunks[start : start + batch_size]
            vectors = embedder.embed(
                [f"{note.title}\n{chunk.text}" for chunk in batch], prefix="passage: "
            )
            points.extend(
                {
                    "id": _point_id(chunk.key),
                    "vector": vector,
                    "payload": {
                        "note_id": note_id,
                        "chunk_index": chunk.index,
                        "start": chunk.start,
                        "end": chunk.end,
                        "title": note.title,
                        "sha256": note.sha256,
                    },
                }
                for chunk, vector in zip(batch, vectors, strict=True)
            )
        for start in range(0, len(points), 128):
            client.upsert(points[start : start + 128])
        chunks_written += len(points)
        records[note_id] = {
            "id": note_id,
            "title": note.title,
            "lang": note.lang,
            "status": "current",
            "sha256": note.sha256,
            "chunk_size": cfg.index.chunk_size,
            "chunk_overlap": cfg.index.chunk_overlap,
            "embedding": embedder.name,
            "chunks": len(chunks),
            "indexed_at": _now(),
        }
        save_e5_registry(cfg, records)
        indexed += 1

    if prune:
        for note_id in [key for key in records if key != "_meta" and key not in notes]:
            records[note_id] = {**records[note_id], "status": "stale", "stale_at": _now()}
            save_e5_registry(cfg, records)
            client.delete_note(note_id)
            del records[note_id]
            save_e5_registry(cfg, records)
            pruned += 1

    current_notes = {
        key for key, entry in records.items() if key != "_meta" and entry.get("status") == "current"
    }
    records["_meta"] = {
        "id": "_meta",
        "kind": "meta",
        "complete": current_notes == set(notes),
        "notes": len(current_notes),
        "expected_notes": len(notes),
        "embedding": embedder.name,
        "updated_at": _now(),
    }
    save_e5_registry(cfg, records)
    return {
        "collection": e5_collection(cfg),
        "notes": len(notes),
        "indexed": indexed,
        "skipped": skipped,
        "pruned": pruned,
        "chunks": chunks_written,
        "embedding": embedder.name,
        "complete": records["_meta"]["complete"],
    }


def _now() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).replace(microsecond=0).isoformat()


def build_e5_index(cfg: Config) -> dict[str, object]:
    """Full (re)build, kept for benchmarks: same code path, forced re-index."""
    path = e5_registry(cfg)
    if path.is_file():
        path.unlink()
    return sync_e5_index(cfg)


def _point_id(key: str) -> int:
    import hashlib

    return int.from_bytes(hashlib.sha256(key.encode()).digest()[:8], "big") & ((1 << 63) - 1)


def drop_e5_index(cfg: Config) -> dict[str, bool]:
    """Rollback: remove the dense index only; the historical one stays intact."""
    client = qdrant.client_for(cfg, "write")
    status, _ = client._request("DELETE", f"/collections/{e5_collection(cfg)}")
    registry = e5_registry(cfg)
    removed = False
    if registry.is_file():
        registry.unlink()
        removed = True
    return {"collection_deleted": status in (200, 404), "registry_removed": removed}


def hybrid_search(cfg: Config, query: str, *, limit: int = 5, budget_tokens: int | None = None) -> SearchResult:
    chunks, notes = chunks_of(cfg)
    by_key = {c.key: c for c in chunks}
    result = SearchResult(query=query, mode="hybrid", notes_considered=len(notes))
    if not chunks:
        return result

    registry = load_e5_registry(cfg)
    index = bm25.BM25().index([(c.key, c.text) for c in chunks])
    lexical = index.search(query, limit=20)
    bm25_keys = [key for key, _ in lexical]

    try:
        embedder = _embedder()
    except dense_e5.DenseUnavailable:
        embedder = None
        result.degraded = True
        result.incomplete = True

    current: set[str] = set()
    if embedder is not None:
        # Coverage is measured against the raw files as they are now: a new note, a
        # modified note or a failed run all make the dense side incomplete, even if the
        # last _meta line said "complete".
        for note_id, note in notes.items():
            entry = registry.get(note_id) or {}
            if (
                entry.get("status") == "current"
                and entry.get("sha256") == note.sha256
                and entry.get("chunk_size") == cfg.index.chunk_size
                and entry.get("chunk_overlap") == cfg.index.chunk_overlap
                and entry.get("embedding") == embedder.name
            ):
                current.add(note_id)
        result.incomplete = current != set(notes)
    dense_keys: list[str] = []
    dense_scores: dict[str, float] = {}
    if embedder is not None:
        reader = qdrant.Client(
            cfg.qdrant.url,
            os.environ.get(cfg.qdrant.readonly_key_env),
            cfg.checks.http_timeout_seconds,
            e5_collection(cfg),
        )
        try:
            vector = embedder.embed([query], prefix="query: ")[0]
            for raw in reader.search(vector, cfg.retrieval.hybrid_candidates):
                payload = raw.get("payload") or {}
                key = f"{payload.get('note_id')}#{payload.get('chunk_index')}"
                if payload.get("note_id") not in current:
                    continue  # a stale note must never answer
                if key in by_key:
                    dense_keys.append(key)
                    dense_scores[key] = float(raw.get("score") or 0.0)
        except qdrant.QdrantError:
            result.degraded = True

    exact_hits = exact.find(query, [(note.note_id, note.body) for note in notes.values()])
    exact_keys = [f"{hit.key}#0" for hit in exact_hits if f"{hit.key}#0" in by_key]

    fused = fusion.rrf([dense_keys, bm25_keys, exact_keys], weights=list(RRF_WEIGHTS))
    # When the two lists are disjoint, every head scores 1/(k+1): without a tie-break
    # the ranking would be alphabetical. The dense score decides ties.
    fused.sort(key=lambda item: (-item.score, -dense_scores.get(item.key, 0.0), item.key))
    best_dense = max(dense_scores.values(), default=0.0)
    result.found = bool(exact_keys) or bool(bm25_keys) or best_dense >= DENSE_ABSTENTION
    result.incomplete = result.incomplete or (embedder is not None and current != set(notes))

    budget = budget_tokens or cfg.retrieval.context_budget_tokens
    per_note: dict[str, int] = {}
    tokens = 0
    for item in fused:
        chunk = by_key[item.key]
        if per_note.get(chunk.note_id, 0) >= 2:
            continue
        note = notes[chunk.note_id]
        snippet = vault.snippet(note.body, chunk.start, chunk.end)
        cost = max(1, len(snippet) // 4)
        if tokens + cost > budget:
            break
        per_note[chunk.note_id] = per_note.get(chunk.note_id, 0) + 1
        tokens += cost
        result.hits.append(
            Hit(
                note_id=chunk.note_id,
                title=note.title,
                path=f"{chunk.note_id}.md",
                chunk_index=chunk.index,
                start=chunk.start,
                end=chunk.end,
                snippet=snippet,
                score=item.score,
                source="hybrid" if item.contributions > 1 else "single",
            )
        )
        if len(result.hits) >= limit:
            break
    result.tokens_estimate = tokens
    if not result.found:
        result.hits = []
    return result
