# Benchmark: methodology

**No results are published yet.** Milestone 1 ships detection and planning only; there
is nothing to measure end to end, and publishing numbers before the pipeline exists
would be guesswork.

When results are published they will be measured, not estimated, on the same fixtures
and reported with the exact versions used.

## What will be compared

Two retrieval strategies over the same synthetic corpus:

1. **Direct read** — the note path is known, the agent reads the file.
2. **Hybrid** — exact search, then budgeted Qdrant retrieval, then assembly.

## Metrics

| Metric | How it is measured |
|---|---|
| Answer quality | cases in `fixtures/synthetic/questions.json`, graded answerable / unanswerable |
| Citation accuracy | the returned source path must be the note that actually contains the answer |
| Latency p50 / p95 | wall clock around the retrieval call, ≥ 30 repetitions per case, reported with the host description |
| Input tokens | tokens actually sent to the model, not an estimate from character counts |
| Cost | price × measured tokens, with the price list version and date stated; "unknown" when not known |
| Index size | bytes on disk for Markdown, registry and collection |
| Ingestion time | wall clock for N notes, cold and incremental |

## Corpus

Only `fixtures/synthetic/` — French, English, German, Spanish, Italian and one mixed
document, 6 notes, 7 cases including 2 unanswerable. It is deliberately small: it tests
the retrieval contract, not a leaderboard position.

A larger corpus would have to be synthetic too, and would be published alongside the
script that generated it.

## Rules

- No claim of superiority over another product: only measured numbers on this corpus.
- p50/p95 with the number of samples, never a single run.
- Latency reported separately for cold start and warm calls.
- Anything that could not be measured is listed as such, with the reason.
- No customer data, no private corpus, no internal hostnames.

## Reproducing (once milestone 3 lands)

```bash
python3 scripts/benchmark.py --corpus fixtures/synthetic/corpus     --questions fixtures/synthetic/questions.json --repetitions 30
```

This script does not exist yet; the command above is the intended interface, not a
working example.
