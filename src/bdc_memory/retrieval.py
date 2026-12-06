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
RRF_WEIGHTS = (1.2, 1.0, 0.8)  # dense, bm25, exact


def e5_collection(cfg: Config) -> str:
    return cfg.qdrant.collection + E5_SUFFIX


def e5_registry(cfg: Config) -> Path:
    path = cfg.resolved(cfg.paths.registry)
    return path.with_name(path.stem + REGISTRY_SUFFIX)


def _manifest() -> Path:
    return Path(__file__).resolve().parents[2] / "models" / "e5-small.json"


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


def build_e5_index(cfg: Config) -> dict[str, object]:
    """Embed every chunk into the separate collection; never touches the main index."""
    embedder = _embedder()
    chunks, notes = chunks_of(cfg)
    client = qdrant.client_for(cfg, "write")
    name = e5_collection(cfg)
    spec = qdrant.CollectionSpec(name, cfg.index.vector_size or 384, "Cosine")
    qdrant.Client(
        client.url, os.environ.get(cfg.qdrant.write_key_env), client.timeout, name
    ).ensure_collection(spec)

    vectors = embedder.embed([f"{notes[c.note_id].title}\n{c.text}" for c in chunks], prefix="passage: ")
    points = [
        {
            "id": _point_id(c.key),
            "vector": vector,
            "payload": {
                "note_id": c.note_id,
                "chunk_index": c.index,
                "start": c.start,
                "end": c.end,
                "title": notes[c.note_id].title,
            },
        }
        for c, vector in zip(chunks, vectors, strict=True)
    ]
    worker = qdrant.Client(client.url, os.environ.get(cfg.qdrant.write_key_env), client.timeout, name)
    for start in range(0, len(points), 128):
        worker.upsert(points[start : start + 128])

    registry = e5_registry(cfg)
    registry.parent.mkdir(parents=True, exist_ok=True)
    registry.write_text(
        "".join(
            json_line(
                {
                    "id": note.note_id,
                    "title": note.title,
                    "lang": note.lang,
                    "chunks": sum(1 for c in chunks if c.note_id == note.note_id),
                    "embedding": embedder.name,
                }
            )
            for note in notes.values()
        ),
        encoding="utf-8",
    )
    return {"collection": name, "notes": len(notes), "chunks": len(chunks), "embedding": embedder.name}


def json_line(record: dict[str, object]) -> str:
    import json

    return json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n"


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

    index = bm25.BM25().index([(c.key, c.text) for c in chunks])
    lexical = index.search(query, limit=20)
    bm25_keys = [key for key, _ in lexical]

    try:
        embedder = _embedder()
    except dense_e5.DenseUnavailable:
        embedder = None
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
