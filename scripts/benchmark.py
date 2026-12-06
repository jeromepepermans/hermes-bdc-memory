#!/usr/bin/env python3
"""Reproducible benchmark for the synthetic corpus.

It measures what it can measure, and says so:

* **measured** — ingest duration, per-query latency (p50/p95 over N repetitions),
  citation correctness, answer/not-found correctness, estimated input tokens,
  corpus and embedding versions;
* **not measured** — anything that needs a language model (answer quality,
  hallucination rate, cost per answer), network latency to a remote service, and
  container startup. The vector embedding is a local hashing function: it costs
  nothing and makes no API call, so its cost is zero *by construction*, not an
  estimate.

It never touches an existing collection: it creates ``bdc_bench_<suffix>`` in the
Qdrant you point it at, ingests a temporary copy of the corpus, measures, then
deletes that collection.

Usage:
    python3 scripts/benchmark.py --config config.toml --json
    python3 scripts/benchmark.py --config config.toml --repetitions 50 --out bench.json
"""

from __future__ import annotations

import argparse
import json
import platform
import shutil
import statistics
import sys
import tempfile
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC = REPO_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from bdc_memory import __version__, ingest, qdrant, registry, search  # noqa: E402
from bdc_memory.config import load  # noqa: E402


def percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(0, min(len(ordered) - 1, round(fraction * (len(ordered) - 1))))
    return ordered[rank]


def build_corpus(corpus: Path, root: Path) -> None:
    (root / "vault" / "raw").mkdir(parents=True)
    (root / "vault" / "wiki").mkdir(parents=True)
    for note in sorted(corpus.glob("*.md")):
        shutil.copy2(note, root / "vault" / "raw" / note.name)


def config_for(base, root: Path, collection: str, size: int):
    """Rewrite the configuration so the run is self-contained."""
    from dataclasses import replace

    paths = replace(
        base.paths,
        vault=str(root / "vault"),
        raw=str(root / "vault" / "raw"),
        wiki=str(root / "vault" / "wiki"),
        registry=str(root / "vault" / "registry.jsonl"),
        work_dir=str(root / "work"),
    )
    qdrant_cfg = replace(base.qdrant, collection=collection)
    index = replace(base.index, vector_size=size)
    return replace(base, paths=paths, qdrant=qdrant_cfg, index=index)


def run_mode(cfg, cases: list[dict], mode: str, repetitions: int) -> dict:
    latencies: list[float] = []
    correct = 0
    citations = 0
    tokens = 0
    details = []
    for case in cases:
        for _ in range(repetitions):
            started = time.perf_counter()
            result = search.search(cfg, case["question"], limit=5, mode=mode)
            latencies.append((time.perf_counter() - started) * 1000)
        hit_ids = [hit.note_id for hit in result.hits]
        blob = " ".join(hit.snippet for hit in result.hits).lower()
        if case["expect_answer"]:
            ok = bool(result.found) and case["expected_note"] in hit_ids
            citation_ok = ok and all(term.lower() in blob for term in case["expected_terms"])
        else:
            ok = not result.found
            citation_ok = ok
        correct += 1 if ok else 0
        citations += 1 if citation_ok else 0
        tokens += result.tokens_estimate
        details.append(
            {
                "id": case["id"],
                "found": result.found,
                "correct": ok,
                "citation_correct": citation_ok,
                "tokens": result.tokens_estimate,
                "top": hit_ids[:1],
            }
        )
    return {
        "mode": mode,
        "queries": len(cases),
        "repetitions": repetitions,
        "latency_ms": {
            "p50": round(percentile(latencies, 0.5), 3),
            "p95": round(percentile(latencies, 0.95), 3),
            "mean": round(statistics.fmean(latencies), 3) if latencies else 0.0,
        },
        "correct": correct,
        "accuracy": round(correct / len(cases), 3) if cases else 0.0,
        "citation_accuracy": round(citations / len(cases), 3) if cases else 0.0,
        "tokens_estimate_total": tokens,
        "tokens_estimate_mean": round(tokens / len(cases), 1) if cases else 0.0,
        "cases": details,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark the synthetic corpus end to end.")
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--corpus", type=Path, default=REPO_ROOT / "fixtures" / "synthetic" / "corpus")
    parser.add_argument("--questions", type=Path, default=REPO_ROOT / "fixtures" / "synthetic" / "questions.json")
    parser.add_argument("--repetitions", type=int, default=20)
    parser.add_argument("--vector-size", type=int, default=384)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args(argv)

    base = load(args.config)
    if base.index.vector_size <= 0:
        from dataclasses import replace

        base = replace(base, index=replace(base.index, vector_size=args.vector_size))
    collection = f"bdc_bench_{uuid.uuid4().hex[:8]}"
    cases = json.loads(args.questions.read_text(encoding="utf-8"))["cases"]

    with tempfile.TemporaryDirectory(prefix="bdc-bench-") as temporary:
        root = Path(temporary)
        build_corpus(args.corpus, root)
        cfg = config_for(base, root, collection, args.vector_size)

        client = qdrant.client_for(cfg, "write")
        spec = qdrant.spec_from_config(cfg)
        created = client.get_collection(collection) is None
        if created:
            client.ensure_collection(spec)

        started = time.perf_counter()
        report = ingest.run(cfg)
        ingest_s = time.perf_counter() - started
        if report.errors:
            print(json.dumps({"error": report.errors}), file=sys.stderr)
            return 1

        records = registry.load(cfg.resolved(cfg.paths.registry))
        chunks = sum(int(entry["chunks"]) for entry in records.values())
        langs = sorted({str(entry.get("lang")) for entry in records.values()})

        payload = {
            "tool": "hermes-bdc-memory",
            "version": __version__,
            "measured_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
            "host": {
                "platform": platform.platform(),
                "python": platform.python_version(),
                "qdrant_url": base.qdrant.url,
                "collection": collection,
            },
            "corpus": {
                "notes": len(records),
                "chunks": chunks,
                "languages": langs,
                "source": (
                    str(args.corpus.relative_to(REPO_ROOT))
                    if args.corpus.is_relative_to(REPO_ROOT)
                    else str(args.corpus)
                ),
            },
            "embedding": {
                "name": f"hashing-v1/{args.vector_size}",
                "model_download": False,
                "network": False,
            },
            "ingest": {
                "seconds": round(ingest_s, 3),
                "notes_per_second": round(len(records) / ingest_s, 1) if ingest_s else 0.0,
            },
            "modes": {
                "exact": run_mode(cfg, cases, search.EXACT, args.repetitions),
                "hybrid": run_mode(cfg, cases, search.HYBRID, args.repetitions),
            },
            "costs": {
                "embedding": {
                    "measured": True,
                    "usd": 0.0,
                    "note": "local hashing vectoriser: no model, no API, no network",
                },
                "language_generation": {
                    "measured": False,
                    "usd": None,
                    "reason": "no LLM is called by this project; answer generation is the agent's cost",
                },
            },
            "not_measured": [
                "answer quality and hallucination rate (needs a language model, out of scope)",
                "cost of language generation",
                "network latency to a remote Qdrant",
                "container start-up time",
                "behaviour on a corpus larger than the synthetic fixtures",
            ],
        }

        if created:
            client._request("DELETE", f"/collections/{collection}")

    rendered = json.dumps(payload, indent=2, ensure_ascii=False)
    if args.out:
        args.out.write_text(rendered + "\n", encoding="utf-8")
    if args.as_json:
        print(rendered)
    else:
        print(render_markdown(payload))
    return 0


def render_markdown(payload: dict) -> str:
    corpus = payload["corpus"]
    lines = [
        f"# hermes-bdc-memory benchmark ({payload['version']})",
        "",
        f"- measured at: {payload['measured_at']}",
        f"- host: {payload['host']['platform']} / Python {payload['host']['python']}",
        f"- Qdrant: {payload['host']['qdrant_url']} (collection {payload['host']['collection']}, "
        "created and deleted by this run)",
        f"- corpus: {corpus['notes']} notes, {corpus['chunks']} chunks, languages {', '.join(corpus['languages'])}",
        f"- embedding: {payload['embedding']['name']} (local, no download, no network)",
        f"- ingest: {payload['ingest']['seconds']}s ({payload['ingest']['notes_per_second']} notes/s)",
        "",
        "| mode | p50 ms | p95 ms | accuracy | citation accuracy | tokens/query (est.) |",
        "|---|---|---|---|---|---|",
    ]
    for name, mode in payload["modes"].items():
        lines.append(
            f"| {name} | {mode['latency_ms']['p50']} | {mode['latency_ms']['p95']} | "
            f"{mode['correct']}/{mode['queries']} | {mode['citation_accuracy']:.2f} | "
            f"{mode['tokens_estimate_mean']} |"
        )
    lines += [
        "",
        "Measured: latency, correctness, citation correctness, estimated input tokens, ingest time.",
        "Not measured: answer quality (no LLM is called), generation cost, remote network latency,",
        "container start-up, corpora larger than the fixtures.",
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    sys.exit(main())
