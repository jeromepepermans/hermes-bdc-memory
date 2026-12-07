"""Hybrid retrieval that always returns a source.

Read-first is the default behaviour of the agent: when it knows the note, it
reads it. This module is the fallback, and it answers three questions honestly:

* *which notes mention this?* — lexical scan of the wiki, with a source path and
  the paragraph that matched;
* *which notes are close in meaning?* — vector search in Qdrant, with the exact
  chunk offsets so the returned text is the file's text, not a copy;
* *is the answer there at all?* — when neither signal clears ``min_score``, the
  result says ``found: false`` instead of returning a plausible-looking paragraph.

Every hit carries ``path``, ``note_id`` and ``stale`` (true when the file's hash no
longer matches the registry, i.e. the index lags behind the vault).
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from pathlib import Path

from bdc_memory import qdrant, registry, vault
from bdc_memory.config import Config
from bdc_memory.embedding import embedder_for, tokenize

EXACT = "exact"
HYBRID = "hybrid"
PARAGRAPH_SPLIT = "\n\n"

# Function words in the languages the fixtures use. They carry no evidence, and
# counting them would let "quel est le taux de..." match every note.
STOPWORDS = frozenset(
    """
    a an the and or of in on at to for with from by is are was were be been
    de la le les des du un une et ou en dans sur pour par avec sans au aux ce
    cette ces quel quelle quels quelles est sont ete a ai as ont
    der die das den dem des ein eine einer eines und oder ist sind im in mit
    von zu fur auf aus bei nach
    el los las del y o es son en con por para de un una
    il lo gli della delle dei degli e o sono in con per su di un una da nel nella
    what which how why when where who does do did can could should would
    combien comment pourquoi quand ou qui que quoi faire
    """.split()
)


@dataclass
class Hit:
    note_id: str
    title: str
    path: str
    chunk_index: int
    start: int
    end: int
    snippet: str
    score: float
    source: str
    stale: bool = False

    def as_dict(self) -> dict[str, object]:
        return {
            "note_id": self.note_id,
            "title": self.title,
            "path": self.path,
            "chunk_index": self.chunk_index,
            "start": self.start,
            "end": self.end,
            "snippet": self.snippet,
            "score": round(self.score, 4),
            "source": self.source,
            "stale": self.stale,
        }


@dataclass
class SearchResult:
    query: str
    hits: list[Hit] = field(default_factory=list)
    found: bool = False
    degraded: bool = False
    mode: str = HYBRID
    tokens_estimate: int = 0
    took_ms: float = 0.0
    notes_considered: int = 0
    incomplete: bool = False

    def as_dict(self) -> dict[str, object]:
        return {
            "query": self.query,
            "found": self.found,
            "mode": self.mode,
            "degraded": self.degraded,
            "tokens_estimate": self.tokens_estimate,
            "took_ms": round(self.took_ms, 2),
            "notes_considered": self.notes_considered,
            "incomplete": self.incomplete,
            "hits": [hit.as_dict() for hit in self.hits],
        }


def search(
    cfg: Config,
    query: str,
    *,
    limit: int = 8,
    budget_tokens: int | None = None,
    mode: str = HYBRID,
) -> SearchResult:
    started = time.perf_counter()
    budget = budget_tokens or cfg.retrieval.context_budget_tokens
    result = SearchResult(query=query, mode=mode)
    raw_terms = tokenize(query)
    terms = [term for term in raw_terms if term not in STOPWORDS] or raw_terms
    if not terms:
        result.found = False
        result.took_ms = (time.perf_counter() - started) * 1000
        return result

    records = registry.load(cfg.resolved(cfg.paths.registry))
    result.notes_considered = len(records)
    wiki_dir = cfg.resolved(cfg.paths.wiki)
    bodies = _load_bodies(wiki_dir, records)

    candidates: dict[tuple[str, int], Hit] = {}
    if cfg.retrieval.exact_search:
        for note_id, hit in _exact(records, bodies, terms):
            candidates[(note_id, hit.chunk_index)] = hit

    if mode == HYBRID and cfg.index.vector_size > 0:
        vector_hits, degraded = _vector(cfg, query, limit, terms)
        result.degraded = degraded
        for hit in vector_hits:
            key = (hit.note_id, hit.chunk_index)
            if key in candidates:
                existing = candidates[key]
                existing.score = min(1.0, max(existing.score, hit.score) + 0.05)
                existing.source = HYBRID
                if not existing.snippet:
                    existing.snippet = hit.snippet
            else:
                candidates[key] = hit

    ranked = sorted(candidates.values(), key=lambda h: (-h.score, h.note_id, h.chunk_index))
    best = ranked[0].score if ranked else 0.0
    threshold = cfg.retrieval.min_score
    # An exact hit means at least one query term is literally in the note: that is
    # evidence, even when the vector score is low (short queries, rare words).
    exact_present = any(hit.source in (EXACT, HYBRID) and hit.score >= 0.5 for hit in ranked)

    tokens = 0
    for hit in ranked:
        cost = max(1, math.ceil(len(hit.snippet) / 4)) + max(1, math.ceil(len(hit.title) / 4))
        if tokens + cost > budget:
            break
        result.hits.append(hit)
        tokens += cost
        if len(result.hits) >= limit:
            break
    result.tokens_estimate = tokens
    result.found = bool(result.hits) and (best >= threshold or exact_present)
    if not result.found:
        result.hits = []
    result.took_ms = (time.perf_counter() - started) * 1000
    return result


def _load_bodies(wiki_dir: Path, records: dict[str, dict]) -> dict[str, tuple[str, str]]:
    bodies: dict[str, tuple[str, str]] = {}
    for note_id, entry in records.items():
        path = wiki_dir / Path(entry.get("path") or f"{note_id}.md").name
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        _, body = vault.split_frontmatter(text)
        bodies[note_id] = (body, text)
    return bodies


def _exact(records: dict[str, dict], bodies: dict[str, tuple[str, str]], terms: list[str]):
    wanted = set(terms)
    for note_id, (body, _raw) in bodies.items():
        title = str(records[note_id].get("title") or "")
        note_tokens = set(tokenize(body)) | set(tokenize(title))
        matched = wanted & note_tokens
        if not matched:
            continue
        # Coverage is a property of the whole note; the paragraph only locates
        # the snippet. A term present in the title still counts as evidence.
        score = len(matched) / len(wanted)
        best_paragraph = ""
        best_local = 0
        for paragraph in body.split(PARAGRAPH_SPLIT):
            if not paragraph.strip():
                continue
            local = len(matched & set(tokenize(paragraph)))
            if local > best_local:
                best_local = local
                best_paragraph = paragraph
        if not best_paragraph:
            best_paragraph = body[:400]
        best_score = score
        entry = records[note_id]
        start, end = _locate(body, best_paragraph)
        snippet = _snippet_for(body, start, end, terms)
        yield note_id, Hit(
            note_id=note_id,
            title=str(entry.get("title") or note_id),
            path=str(entry.get("path") or f"{note_id}.md"),
            chunk_index=-1,
            start=start,
            end=end,
            snippet=snippet,
            score=min(1.0, best_score),
            source=EXACT,
            stale=_stale(entry, body),
        )


def _snippet_for(body: str, start: int, end: int, terms: list[str], width: int = 240) -> str:
    """A snippet centred on the first query term, so the answer is inside it."""
    window = body[start:end]
    lowered = window.lower()
    positions = [lowered.find(term) for term in terms if lowered.find(term) >= 0]
    if not positions:
        return vault.snippet(body, start, end, width)
    left = max(0, min(positions) - 60)
    return window[left : left + width].strip()


def _locate(body: str, paragraph: str) -> tuple[int, int]:
    index = body.find(paragraph)
    if index < 0:
        return 0, min(len(body), 240)
    return index, index + len(paragraph)


def _stale(entry: dict, body: str) -> bool:
    return bool(entry.get("sha256")) and entry["sha256"] != vault.sha256_text(body)


def _vector(cfg: Config, query: str, limit: int, terms: list[str]) -> tuple[list[Hit], bool]:
    client = qdrant.client_for(cfg, "read")
    embedder = embedder_for(cfg)
    try:
        raw_hits = client.search(embedder.embed(query), cfg.retrieval.hybrid_candidates)
    except qdrant.QdrantError:
        return [], True

    records = registry.load(cfg.resolved(cfg.paths.registry))
    wiki_dir = cfg.resolved(cfg.paths.wiki)
    bodies: dict[str, str] = {}
    hits: list[Hit] = []
    for raw in raw_hits:
        payload = raw.get("payload") or {}
        note_id = str(payload.get("note_id") or "")
        if not note_id:
            continue
        if note_id not in bodies:
            path = wiki_dir / Path(payload.get("path") or f"{note_id}.md").name
            try:
                _, body = vault.split_frontmatter(path.read_text(encoding="utf-8"))
            except OSError:
                continue
            bodies[note_id] = body
        body = bodies[note_id]
        start = int(payload.get("start") or 0)
        end = int(payload.get("end") or min(len(body), start + 240))
        entry = records.get(note_id, {})
        hits.append(
            Hit(
                note_id=note_id,
                title=str(payload.get("title") or entry.get("title") or note_id),
                path=str(payload.get("path") or f"{note_id}.md"),
                chunk_index=int(payload.get("chunk_index") or 0),
                start=start,
                end=end,
                snippet=_snippet_for(body, start, end, terms),
                score=max(0.0, min(1.0, float(raw.get("score") or 0.0))),
                source=HYBRID,
                stale=_stale(entry, body),
            )
        )
        if len(hits) >= limit:
            break
    return hits, False


def render_text(result: SearchResult) -> str:
    lines = [
        f"query: {result.query}",
        f"found: {'yes' if result.found else 'no'}"
        + (f"  ({len(result.hits)} hit(s), {result.tokens_estimate} estimated tokens)" if result.found else ""),
    ]
    if result.degraded:
        lines.append("degraded: vector search unavailable, lexical results only")
    if not result.found:
        lines.append("nothing in the corpus answers this; say so instead of guessing.")
        return "\n".join(lines) + "\n"
    for hit in result.hits:
        marker = " (!)" if hit.stale else ""
        lines.append("")
        lines.append(f"[{hit.score:.2f}] {hit.title} — {hit.path} (chunk {hit.chunk_index}){marker}")
        lines.append("    " + hit.snippet.replace("\n", "\n    "))
    return "\n".join(lines) + "\n"
