# Hybrid benchmark: lexical, BM25, E5, hybrid

Reproduce with:

```bash
python3 scripts/fetch_e5.py --into ~/.cache/bdc-e5
BDC_E5_MODEL_DIR=~/.cache/bdc-e5 python3 scripts/benchmark_hybrid.py --config <cfg> --repetitions 10
```

Corpus: the 6-note / 7-chunk `fixtures/synthetic/parity/` corpus, 6 queries (2 synonyms
without lexical overlap, 1 exact reference, 1 direct, 2 unanswerable). Qdrant: stored
vectors, local. E5: pinned ONNX snapshot. Measured on a Linux x86_64 host, Python 3.11.

| strategy | top-1 | abstention | p50 ms | p95 ms |
|---|---|---|---|---|
| lexical (hashing + exact) | 0.50 | 0.50 | 4.38 | 5.25 |
| BM25 | 0.50 | 1.00 | 0.05 | 0.16 |
| E5 dense | 0.75 | 1.00 | 15.26 | 35.40 |
| **hybrid (E5 + BM25 + exact, RRF)** | **0.75** | **1.00** | **15.85** | **22.82** |

Reading it honestly:

- **No strategy reaches 1.00 on top-1** with 6 queries. One answerable question falls
  below the 0.80 dense threshold and is abstained; that is a threshold calibration
  question, not a ranking win.
- **Hybrid equals dense on this corpus**, and beats every other path on the combination
  of accuracy and abstention. It is *not* proven better than dense alone here: with six
  notes, the two overlap almost completely. A larger synthetic corpus is needed before
  claiming a fusion gain.
- **BM25 is 300× faster than the dense path** but blind to the synonyms, which is exactly
  why the dense half exists.
- **Abstention**: lexical answers one absent question (0.50), BM25 and hybrid refuse both.
- **Latency**: the first hybrid version took 2.6 s per query because the ONNX session was
  rebuilt each call. Caching the embedder brought it to 15.85 ms. Peak RSS growth is
  reported as 0.0 MB because the model is loaded before the measurement window.

Not measured: answer quality and hallucination rate (no language model is called),
generation cost, any production corpus, remote network latency, container start-up,
behaviour beyond 7 chunks. Costs are zero by construction: local ONNX, no API.
