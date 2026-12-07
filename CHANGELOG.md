# Changelog
## 0.4.2

- Version metadata aligned: pyproject and `bdc_memory.__version__` both report 0.4.2.
  0.4.1 shipped with 0.4.0 in its metadata, so an installation self-reported the wrong
  version.
- Wheel verified: name, `Version:` metadata, pinned E5 manifest inside the package and
  `--version` after a clean-venv install.


## 0.4.1

- `ingest --hybrid`: the dense index is synced by the CLI, after the historical pass,
  for the first install and for every recurring run. A note ingested after 0.4.0 was
  previously reachable only by the lexical path.
- Incremental and resumable: an entry is marked `stale` and flushed before its points
  are deleted or replaced, so an interrupted run — or a raw file reverted to its older
  version — is repaired by the next ingestion.
- `incomplete` now derives from real coverage (body hash, chunking, model revision)
  instead of a `_meta` line, and E5 being unavailable also reports it. BM25 and exact
  never depend on the dense index.
- The E5 collection is pinned to 384 dimensions and refuses an incompatible one instead
  of mixing vectors.
- The pinned manifest ships inside the wheel.

All notable changes are documented here. Format loosely follows
[Keep a Changelog](https://keepachangelog.com/), and the project intends to follow
Semantic Versioning once it has a public API.

## [Unreleased]

### Planned
- Milestone 2: `apply` (idempotent, backup-first), Qdrant collection creation,
  MCP registration, profile activation with digest approval.
- Milestone 3: `verify` with real ingestion and retrieval, `backup`, `restore`,
  `rollback`, rehearsed interruption and recovery from an indexing interruption.
- Milestone 4: measured benchmark, production runbook, compatibility matrix,
  release checklist.

## [0.3.0] — 2026-12-06

First public, installable release under MIT. It is a working pipeline with a
synthetic corpus, an ephemeral-runner test suite and a real Hermes Agent tool call;
it is **not** a production-proven installation, and the limits below are part of
the release, not fine print.

Milestone 3: ingestion, hybrid retrieval, MCP server, verification, restore.

### Added
- `ingest`: raw → wiki → registry → Qdrant. Incremental (hash + embedding version),
  resumable (registry written after each note), idempotent (second run indexes nothing),
  with explicit pruning of notes removed from `raw/`. Never touches `raw/`.
- `hashing-v1` embedding: deterministic, local, no model download, no network, no cost.
  Documented as lexical, not neural: the benchmark says what it can and cannot claim.
- `search`: exact lexical scan + vector search fused, every hit carrying `path`,
  `note_id`, chunk offsets and a snippet centred on the matched term; `found: false`
  when the corpus does not answer; `degraded: true` when Qdrant is down and lexical
  evidence remains; context budget honoured; stale files flagged against the registry.
- `mcp`: read-only MCP server (stdio JSON-RPC) exposing `search_memory`, `get_note`,
  `list_sources`, `memory_status`. Read-only key only, no write tool, retrieved text
  labelled as data. Proven with a real MCP client session in the test suite.
- `verify`: registry, file hashes, point count, retrieval cases (including two
  deliberately unanswerable questions) and an in-process MCP call; exit 2 on failure.
- `restore` / `rollback`: restore the bytes of a backup, refuse a file changed since
  apply, refuse when there is no manifest to prove ownership, never delete.
- Benchmark script: measured latency (p50/p95), correctness, citation accuracy and
  estimated tokens, with an explicit "not measured" list.
- CI: real-Qdrant job now runs end-to-end ingest/search/verify and the benchmark, and
  uploads `benchmark.json` as an artifact.
- `scripts/hermes_e2e.py`: proves a **real, pinned Hermes Agent** (0.15.2, throwaway
  `HERMES_HOME`) discovers the MCP tools through `hermes mcp add`, calls
  `search_memory` itself against a deterministic local stub model (no key, no network,
  no cost), receives the note text and its source path, and repeats the recall in a
  second, fresh session after a restart. A CI job runs it against a real Qdrant.
- `docs/scrib-intake.md`: the raw intake is a file contract, not a Scrib API call;
  fixtures versus real Scrib are distinguished explicitly.

## [0.2.0] — unreleased (branch `feat/milestone-2-apply`)

Milestone 2: idempotent `apply` and persistent state. Still not release-ready: no
ingestion, no retrieval, no `verify`/`restore`/`rollback`, no published benchmark.

### Added
- `apply`: reconciles the host with the plan. Two-phase (decide everything, then write),
  refuses foreign or human-edited files, backs up before every update, is a true no-op on
  a converged host, and starts services only with `--start-services --approve <digest>`.
- `state.py`: persistent manifest (schema 1) with per-file hashes, ownership and drift
  detection, atomic writes, timestamped backups with `pre-state.json`, bounded retention.
- `qdrant.py`: minimal REST client (health, collection read/create) with separate
  read/write clients, no key in any message, bounded timeouts.
- `[index]` configuration section (`vector_size`, `distance`, `embedding_model`):
  `vector_size = 0` keeps collection creation deferred instead of guessing a dimension.
- `skills/hermes-bdc-memory/scripts/apply.py`: standalone entry point.
- Tests: manifest/ownership/backup unit tests, a protocol-faithful Qdrant stub,
  apply integration tests (idempotence, refusal, drift, backup, collection, recovery),
  and a `qdrant_live` test that runs against a real container in CI.
- CI: `integration-qdrant` job — ephemeral `qdrant/qdrant:v1.20.3` container, collection
  creation and read-only key denial, no production host involved.
- Exit code `3` (refused by a safety rule) and `4` (partial) documented and tested.
- Crash recovery: a file whose content is exactly the desired one is *adopted* (ownership
  recorded, nothing written), so a crash between the write and the manifest save cannot
  wedge the host. A file with different content is still refused.

### Changed
- `plan`: the collection component becomes creatable once `[index] vector_size` is
  pinned; it stays `blocked` at 0, with the reason spelled out.
- `config.example.toml`: pins `qdrant_image_tag = "v1.20.3"` (the tag CI exercises) and
  documents the new `[index]` section.
- `README.md` / `README.fr.md`: install section with the guarantees table, backup
  behaviour, apply exit codes and new troubleshooting rows.

## [0.1.0] — 2026-12-06

First milestone: skeleton and read-only tooling. Not release-ready.

### Added
- `doctor`: read-only detection of OS, Python, git, Docker/Compose, Qdrant, Hermes
  home and CLI, vault, raw intake, registry, work directory, ports, disk, version
  pins; text and `--json` output; `--strict`; exit codes 0/1/2.
- `plan`: dry run listing components, states, per-action detail, unified diffs,
  backup targets, interruption points and a `sha256:` approval digest;
  `--json`, `--no-diff`, `--output`.
- Configuration in TOML (stdlib `tomllib`), validated: separate read/write
  credential variables, unknown keys warned, wrong types refused.
- Hermes skill at `skills/hermes-bdc-memory/` with standalone `doctor`/`plan`
  entry points and four references.
- Synthetic multilingual fixture corpus (fr/en/de/es/it + mixed) and retrieval
  expectations including two deliberate "no answer in corpus" cases.
- Bilingual README (EN/FR) with language switch, architecture diagram, quickstart,
  compatibility, troubleshooting.
- `docs/`: architecture, runbook, compatibility, benchmark methodology,
  licensing note, interruption approval.
- CI: lint, tests on Python 3.11/3.12/3.13, and a secret scan over the full history.
- `scripts/secret_scan.py`: stdlib scanner (working tree, staged, all commits).
- `LICENSE` (MIT, owner-approved), `pyproject.toml` metadata and both READMEs updated
  to match; `tests/test_license.py` keeps the three in sync.

### Notes
- Qdrant image tag and embedding model are intentionally not pinned yet. `doctor`
  reports this as a warning and `plan` marks the stack and collection as blocked.
- No licence file: MIT is proposed and awaits the owner's approval.
