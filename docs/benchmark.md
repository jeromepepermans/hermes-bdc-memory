# Benchmark

Two different things live here: what this project measures, and what it refuses to
pretend it measures.

## How to reproduce

```bash
# CI: .github/workflows/ci.yml, job integration-qdrant (ephemeral Ubuntu runner,
# real qdrant/qdrant:v1.20.3 container, synthetic corpus)
python scripts/benchmark.py --config config.example.toml --repetitions 20 --json

# locally, against your own Qdrant
python scripts/benchmark.py --config ~/.config/hermes-bdc-memory/config.toml --repetitions 20
```

The script creates a throwaway collection (`bdc_bench_<random>`), ingests a temporary copy
of `fixtures/synthetic/corpus`, measures, then deletes that collection. It never touches
an existing collection and never writes into a vault outside its temporary directory.

## What is measured

| Metric | How |
|---|---|
| Ingest duration | wall clock around `ingest`, notes/second |
| Query latency | p50 and p95 over N repetitions per question, per mode |
| Correctness | answerable questions must return the expected note; unanswerable ones must return `found: false` |
| Citation accuracy | the expected term must appear in the returned snippet |
| Input tokens | estimated at characters/4 of the returned snippets + titles — an estimate, labelled as such |
| Corpus and versions | notes, chunks, languages, embedding name, Qdrant URL, Python and platform |

Two modes are compared on the same fixtures and the same collection:

- **exact** — lexical scan of the wiki only, no vector call;
- **hybrid** — lexical scan + vector search fused, with the source path kept.

## What is not measured

- **Answer quality, hallucination rate, cost per answer.** No language model is called by
  this project; generation happens in the agent, and its cost is the agent's. Inventing a
  number here would be the easiest way to lie.
- **Remote network latency** to a Qdrant on another host, and container start-up time.
- **Behaviour on a large corpus.** The fixtures are six notes; the numbers describe the
  pipeline, not a scale claim.
- **Neural embedding quality.** `hashing-v1` is a local, deterministic, lexical vectoriser:
  it costs nothing and makes no API call, so its cost is zero *by construction*, not an
  estimate. Retrieval quality measured with it says nothing about quality with a trained
  model.

## Results

Measured on the CI runner, not on the author's machine — see the `benchmark` artifact of
the run referenced below. The table is filled from the artifact, never typed by hand.

| Field | Value |
|---|---|
| Run | CI `integration-qdrant`, commit `PENDING` |
| Host | GitHub-hosted `ubuntu-latest`, ephemeral |
| Qdrant | `qdrant/qdrant:v1.20.3`, container, loopback |
| Corpus | 6 notes, 7 chunks, fr/en/de/es/it + mixed |
| Embedding | `hashing-v1/384` |

| Mode | p50 ms | p95 ms | Correct | Citation accuracy | Tokens/query (est.) |
|---|---|---|---|---|---|
| exact | _filled from CI_ | | | | |
| hybrid | _filled from CI_ | | | | |

## Reading the numbers

- Latency is dominated by the round trip to Qdrant, not by the hashing vectoriser.
- Hybrid returns more snippets than exact, so it costs more tokens and cites more often:
  that trade-off is the point of the comparison, not a defect.
- A "correct" answer means the right note came first; it does not mean the agent answered
  well. The agent's prose is out of scope here.
