# Release notes — 0.4.0

**Hybrid retrieval, separate index, verified migration.** MIT, no deployment, no
production support claimed.

## Install

```bash
git clone --branch v0.4.0 https://github.com/jeromepepermans/hermes-bdc-memory.git
cd hermes-bdc-memory
python3 skills/hermes-bdc-memory/scripts/doctor.py --config config.example.toml
```

Hybrid needs the dense extra and the pinned model:

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install ".[e5]"
python3 scripts/fetch_e5.py --into ~/.cache/bdc-e5     # verifies both sha256
export BDC_E5_MODEL_DIR=~/.cache/bdc-e5
```

## What it adds

- **`retrieval.py`**: a distinct `<collection>_e5` index with its own `*.e5.jsonl`
  registry, E5 + BM25 + exact fused **per chunk** (RRF k=60, weights 1.2/1.0/0.8), then
  grouped by note. The 0.3.0 index and registry are never touched.
- **`drop_e5_index`**: removes the dense side only. The historical registry stays
  byte-identical — tested against an index written by the real v0.3.0 code.
- **MCP**: `search_memory_hybrid` beside the unchanged `search_memory`.
- **E5 pinned**: Xenova/multilingual-e5-small @ `761b726d` (MIT), base
  intfloat/multilingual-e5-small @ `614241f6` (MIT), sha256 verified at fetch and at load.
- **Benchmark** `scripts/benchmark_hybrid.py` and [benchmark-hybrid.md](benchmark-hybrid.md).
- **CI**: a job that fetches the snapshot and **fails if an E5 test is skipped**, a job
  that installs the published v0.3.0 and runs the migration, and the Hermes end-to-end
  job now calls `search_memory_hybrid` with real E5 and a real Qdrant, then rolls back.

## Measured (synthetic, 6 notes, 7 chunks)

| strategy | top-1 | abstention | p50 ms | p95 ms |
|---|---|---|---|---|
| lexical | 0.50 | 0.50 | 4.38 | 5.25 |
| BM25 | 0.50 | 1.00 | 0.05 | 0.16 |
| E5 | 0.75 | 1.00 | 15.26 | 35.40 |
| hybrid | 0.75 | 1.00 | 15.85 | 22.82 |

## Limits

1. Six notes is a contract test, not a capacity claim; hybrid is not yet proven better
   than dense alone.
2. One answerable question abstains at the 0.80 threshold: it is calibrated on this
   corpus and must be re-tuned on a larger one.
3. No production installation has been rehearsed; Scrib remains a file contract, untested
   with a real job.
4. Dense needs ~118 MB of model files and `onnxruntime`; the lexical modes need nothing.
5. Backups still cover generated files only; notes are the operator's to back up.
