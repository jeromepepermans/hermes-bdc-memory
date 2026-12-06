#!/usr/bin/env python3
"""Reproducible benchmark: lexical, BM25, E5 and hybrid, on the parity corpus.

Measured: top-1 accuracy, abstention, latency p50/p95, peak RSS growth.
Not measured: answer quality (no model is called), generation cost, remote network,
container start-up, any production corpus. Costs are zero by construction: local
hashing for lexical, local ONNX for E5, no API call anywhere.

    python3 scripts/benchmark_hybrid.py --config config.toml --json
"""

from __future__ import annotations

import argparse
import json
import os
import resource
import sys
import tempfile
import time
import uuid
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from bdc_memory import bm25, dense_e5, ingest, qdrant, retrieval, search, vault  # noqa: E402
from bdc_memory.config import load  # noqa: E402

CORPUS = REPO_ROOT / "fixtures" / "synthetic" / "parity" / "corpus.json"


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    return ordered[max(0, min(len(ordered) - 1, round(fraction * (len(ordered) - 1))))]


def rss_mb() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


def build_vault(root: Path, corpus: dict) -> Path:
    raw = root / "vault" / "raw"
    raw.mkdir(parents=True)
    for note in corpus["notes"]:
        head = f"---\nid: {note['id']}\nlang: {note['lang']}\nproject: {note['project']}\n---\n\n"
        (raw / f"{note['id']}.md").write_text(head + f"# {note['title']}\n\n{note['text']}\n", encoding="utf-8")
    return raw


def timeit(fn, repetitions: int) -> tuple[list[float], object]:
    latencies = []
    result = None
    for _ in range(repetitions):
        start = time.perf_counter()
        result = fn()
        latencies.append((time.perf_counter() - start) * 1000)
    return latencies, result


def evaluate(name: str, runner, cases: list[dict], repetitions: int) -> dict:
    rss_before = rss_mb()
    latencies: list[float] = []
    correct = abstained = answered_when_absent = 0
    details = []
    for case in cases:
        query = case["query"]
        sample, result = timeit(lambda query=query: runner(query), repetitions)
        latencies.extend(sample)
        hit = bool(getattr(result, "found", False))
        top = result.hits[0].note_id if hit and getattr(result, "hits", None) else None
        if case.get("expect_absent"):
            abstained += 1 if not hit else 0
            answered_when_absent += 1 if hit else 0
        else:
            correct += 1 if top == case["expect_note"] else 0
        details.append({"id": case["id"], "found": hit, "top": top})
    answerable = sum(1 for case in cases if not case.get("expect_absent"))
    absent = sum(1 for case in cases if case.get("expect_absent"))
    return {
        "strategy": name,
        "top1_accuracy": round(correct / answerable, 3) if answerable else 0.0,
        "abstention": round(abstained / absent, 3) if absent else None,
        "answered_when_absent": answered_when_absent,
        "latency_ms": {
            "p50": round(percentile(latencies, 0.5), 2),
            "p95": round(percentile(latencies, 0.95), 2),
        },
        "rss_growth_mb": round(rss_mb() - rss_before, 1),
        "cases": details,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark lexical / BM25 / E5 / hybrid.")
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--repetitions", type=int, default=10)
    parser.add_argument("--json", action="store_true", dest="as_json")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)

    base = load(args.config)
    corpus = json.loads(CORPUS.read_text(encoding="utf-8"))
    cases = corpus["queries"]
    collection = f"bdc_bench_e5_{uuid.uuid4().hex[:8]}"

    with tempfile.TemporaryDirectory(prefix="bdc-bench-e5-") as temporary:
        root = Path(temporary)
        raw = build_vault(root, corpus)
        import dataclasses

        paths = dataclasses.replace(
            base.paths,
            vault=str(root / "vault"),
            raw=str(raw),
            wiki=str(root / "vault" / "wiki"),
            registry=str(root / "vault" / "registry.jsonl"),
            work_dir=str(root / "work"),
        )
        cfg = dataclasses.replace(
            base,
            paths=paths,
            qdrant=dataclasses.replace(base.qdrant, collection=collection),
            index=dataclasses.replace(base.index, vector_size=384),
        )
        (root / "vault" / "wiki").mkdir(parents=True, exist_ok=True)
        ingest.run(cfg)
        built = retrieval.build_e5_index(cfg)

        chunks, _notes = retrieval.chunks_of(cfg)
        bm25_index = bm25.BM25().index([(chunk.key, chunk.text) for chunk in chunks])
        embedder = dense_e5.load(Path(os.environ["BDC_E5_MODEL_DIR"]), REPO_ROOT / "models" / "e5-small.json")
        reader = qdrant.Client(
            cfg.qdrant.url, os.environ.get(cfg.qdrant.readonly_key_env), 10.0, retrieval.e5_collection(cfg)
        )
        by_key = {chunk.key: chunk for chunk in chunks}

        def dense_only(query: str):
            try:
                vector = embedder.embed([query], prefix="query: ")[0]
                hits = reader.search(vector, 5)
            except qdrant.QdrantError:
                return search.SearchResult(query=query, found=False)
            result = search.SearchResult(query=query, mode="dense")
            for raw_hit in hits:
                payload = raw_hit.get("payload") or {}
                key = f"{payload.get('note_id')}#{payload.get('chunk_index')}"
                chunk = by_key.get(key)
                if chunk:
                    result.hits.append(
                        search.Hit(
                            note_id=chunk.note_id,
                            title=payload.get("title", ""),
                            path=f"{chunk.note_id}.md",
                            chunk_index=chunk.index,
                            start=chunk.start,
                            end=chunk.end,
                            snippet="",
                            score=float(raw_hit.get("score") or 0.0),
                            source="dense",
                        )
                    )
            result.found = bool(result.hits) and result.hits[0].score >= retrieval.DENSE_ABSTENTION
            return result

        def bm25_only(query: str):
            hits = bm25_index.search(query, limit=5)
            result = search.SearchResult(query=query, mode="bm25")
            for key, score in hits:
                chunk = by_key.get(key)
                if not chunk:
                    continue
                note = vault.load_note(raw / f"{chunk.note_id}.md")
                result.hits.append(
                    search.Hit(
                        note_id=chunk.note_id,
                        title=note.title,
                        path=f"{chunk.note_id}.md",
                        chunk_index=chunk.index,
                        start=chunk.start,
                        end=chunk.end,
                        snippet=vault.snippet(note.body, chunk.start, chunk.end),
                        score=score,
                        source="bm25",
                    )
                )
            result.found = bool(result.hits)
            return result

        results = {
            "lexical": evaluate("lexical", lambda q: search.search(cfg, q), cases, args.repetitions),
            "bm25": evaluate("bm25", bm25_only, cases, args.repetitions),
            "e5": evaluate("e5", dense_only, cases, args.repetitions),
            "hybrid": evaluate("hybrid", lambda q: retrieval.hybrid_search(cfg, q), cases, args.repetitions),
        }

        payload = {
            "tool": "hermes-bdc-memory",
            "measured_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "corpus": {"notes": len(corpus["notes"]), "queries": len(cases), "chunks": built["chunks"]},
            "embedding": built["embedding"],
            "thresholds": {"dense_abstention": retrieval.DENSE_ABSTENTION},
            "strategies": results,
            "costs": {"embedding": "local ONNX, no API, zero by construction", "generation": "not measured"},
            "not_measured": [
                "answer quality and hallucination rate (no language model is called)",
                "any production corpus",
                "remote network latency and container start-up",
                "behaviour beyond 6 notes / 7 chunks",
            ],
        }
        qdrant.Client(
            cfg.qdrant.url, os.environ.get(cfg.qdrant.write_key_env), 10.0, collection
        )._request("DELETE", f"/collections/{retrieval.e5_collection(cfg)}")
        qdrant.Client(
            cfg.qdrant.url, os.environ.get(cfg.qdrant.write_key_env), 10.0, collection
        )._request("DELETE", f"/collections/{collection}")

    rendered = json.dumps(payload, indent=2, ensure_ascii=False)
    if args.out:
        args.out.write_text(rendered + "\n", encoding="utf-8")
    if args.as_json:
        print(rendered)
    else:
        print(render(payload))
    return 0


def render(payload: dict) -> str:
    lines = ["# hybrid benchmark", f"corpus: {payload['corpus']}", ""]
    lines.append("| strategy | top1 | abstention | p50 ms | p95 ms | RSS MB |")
    lines.append("|---|---|---|---|---|---|")
    for name, data in payload["strategies"].items():
        abst = "n/a" if data["abstention"] is None else f"{data['abstention']:.2f}"
        lines.append(
            f"| {name} | {data['top1_accuracy']:.2f} | {abst} | {data['latency_ms']['p50']} | "
            f"{data['latency_ms']['p95']} | {data['rss_growth_mb']} |"
        )
    lines.append("")
    lines.append("Not measured: answer quality, generation cost, production corpus, remote network.")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    sys.exit(main())
