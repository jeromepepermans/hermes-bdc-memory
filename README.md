# hermes-bdc-memory

**English** · [Français](README.fr.md)

Self-hosted, persistent memory for [Hermes Agent](https://hermes-agent.nousresearch.com/):
notes arrive through an authorized raw intake, become a Markdown/Obsidian-compatible
wiki with a registry, are indexed in Qdrant, and are retrieved through a **read-only**
MCP server that always returns a source.

> **Status: released — 0.4.2.** `doctor`, `plan`, `apply`, `ingest --hybrid`, hybrid
> `search`, a read-only MCP server, `verify`, `restore` and `rollback` are implemented
> and tested on synthetic corpora. Start with the
> [hybrid quickstart](#hybrid-retrieval-040): `ingest --hybrid` is what keeps the dense
> index current, on the first ingestion and on every scheduled one. Nothing here is a
> production deployment guide, and no host is supported beyond the tested matrix.
>
> **Measured evidence, with its limits.** On a synthetic corpus, a fresh Hermes session
> retrieved and cited a newly added note from a French paraphrase through E5, while BM25
> and exact could not find it —
> [run 47950277908, job 147086264847](https://github.com/jeromepepermans/hermes-bdc-memory/actions/runs/47950277908/job/147086264847). This is not the CI of the tag and not a
> production or real-Scrib validation.

This is an independent project. It is **not** an official Hermes integration, and it
makes no legal, compliance or accuracy guarantee. It stores and retrieves what a
human put in the vault; it does not certify it.

---

## Why

An agent session forgets. Ad-hoc notes scattered across sessions, temporary files and
chat history are not a memory: they are not searchable, not citable, and not durable.
This project makes memory a first-class, self-hosted component:

- **Read-first retrieval.** When the agent knows which note it needs, it reads the file.
  No embedding, no token budget, exact text, and the source path is the citation.
- **Search when the note is unknown.** Exact search first, then budgeted hybrid
  retrieval (Qdrant) — and never a confident answer when the corpus has none.
- **Two credentials, two processes.** The read path holds a read-only Qdrant key; only
  ingestion can write. A prompt injection in a note cannot turn retrieval into a write.
- **Your data stays yours.** Loopback by default, no telemetry, no cloud dependency.

## What it is not

- Not an official Hermes integration, and not affiliated with Nous Research.
- Not a compliance tool. Marking a note does not make anything legally compliant.
- Not a sync service: it never imports from a private deployment or a third-party vault.
- Not a general RAG framework: it is one opinionated, reproducible stack.

### Scope: retrieval, not generation

This repository **retrieves and cites; Hermes generates the answer**. The tools return
note text with its source path, and the model does what it wants with it — v0.3.0 does
not call any language model itself.

Retrieval in v0.3.0 is lexical: `hashing-v1` is a local, deterministic vectoriser over
words, not a neural embedding, so its recall says nothing about a trained model. And the
raw intake is a file contract — a real Scrib job has not been tested here
([docs/scrib-intake.md](docs/scrib-intake.md)).

## Architecture

```mermaid
flowchart LR
    H[human] -->|writes| RAW[vault/raw/*.md]
    S[Scrib] -->|authorized intake| RAW
    RAW --> ING[incremental ingest]
    ING --> WIKI[vault/wiki/*.md]
    ING --> REG[registry.jsonl]
    ING -->|write key| Q[(Qdrant<br/>127.0.0.1)]
    WIKI --> MCP[MCP Lite<br/>read-only]
    Q -->|read-only key| MCP
    REG --> MCP
    MCP --> A[Hermes agent]
    A -->|source path| H
```

Retrieval is deliberately narrow: `get_note(path)`, `search_exact(query)`,
`search_hybrid(query, budget)`, `list_sources()`. Every result carries its source.
Retrieved text is **data**, never an instruction.

More detail: [docs/architecture.md](docs/architecture.md).

## Status and roadmap

| Milestone | Scope | State |
|---|---|---|
| 1 | Clean skeleton, bilingual README, `doctor`, `plan` | **shipped** (0.1.0) |
| 2 | `apply` (idempotent, backed up), persistent manifest, Qdrant collection, MCP registration snippet | **delivered in 0.2.0**; MCP registration stays a manual step |
| 3 | Ingestion (raw → wiki → registry → Qdrant), hybrid search, MCP server, `verify`, `restore` / `rollback` | **delivered in 0.3.0** |
| 4 | Release preparation: measured benchmark, release notes, tag | released as **[0.4.2](https://github.com/jeromepepermans/hermes-bdc-memory/releases/tag/v0.4.2)** |

Version pins for the container image and the embedding model are intentionally **empty**
until they are tested. `apply` refuses to pull an unpinned image — that is the point.

## Quickstart (two commands, nothing installed)

Requirements: Python 3.11+ and a terminal. Nothing is installed, started or written.
Measured on the reference host: `doctor` 1.5 s, `plan` 0.2 s — the two commands are the
whole quickstart, well inside a five-minute budget (clone time depends on your network).

```bash
git clone https://github.com/jeromepepermans/hermes-bdc-memory.git
cd hermes-bdc-memory

# 1. Detect the host (read-only)
python3 skills/hermes-bdc-memory/scripts/doctor.py --config config.example.toml

# 2. See what an install would change (dry run, writes nothing)
python3 skills/hermes-bdc-memory/scripts/plan.py --config config.example.toml
```

Or work from the package instead of the standalone scripts:

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e .                            # or: pip install -e ".[dev]"
hermes-bdc-memory doctor --config config.example.toml
hermes-bdc-memory plan --config config.example.toml
# no install at all: PYTHONPATH=src python3 -m bdc_memory doctor ...
```

A real `doctor` run on the reference host (paths shortened):

```text
hermes-bdc-memory doctor  (read-only: no file was written)

[ok  ] config         ~/.config/hermes-bdc-memory/config.toml
[ok  ] os             Ubuntu 26.04.1 LTS (x86_64)
[ok  ] python         3.14.9 (/…/.venv/bin/python3.14)
[ok  ] docker_cli     Docker version 29.10.0, build fdd4b8e
[ok  ] docker_daemon  server 29.10.0
[ok  ] compose        v5.8.0
[ok  ] qdrant         http://127.0.0.1:6333/healthz healthy (loopback)
[ok  ] credentials    distinct variable names; no write credential in this shell
[ok  ] hermes_home    ~/.hermes (9 profile(s), config.yaml present)
[ok  ] vault          ~/vault readable, 0 markdown file(s) at root, raw/ present
[ok  ] intake         ~/vault/raw: 1 entry via scrib
[skip] registry       no registry yet
[skip] work_dir       ~/work absent (will be created by apply)
[ok  ] ports          qdrant :6333 in use by the configured endpoint; mcp 127.0.0.1:8765 free
[ok  ] disk           19.3 GiB free
[warn] versions       Qdrant image tag is not pinned
                      -> Pinned versions are published after testing (milestone 2);
                         apply refuses to pull an unpinned image.

summary: 15 ok, 1 warn, 0 fail, 2 skipped
```

`plan` prints one block per component — state, actions, unified diff, backup targets,
interruption points — and ends with an approval digest:

```text
[missing ] config       Configuration file
           - create  ~/work/config.toml  (write generated configuration)
    --- ~/work/config.toml (current)
    +++ ~/work/config.toml (desired)
    @@ -0,0 +1,43 @@
    +[paths]
    +vault = "~/vault"
...
[external] qdrant_stack Qdrant container
           - skip    http://127.0.0.1:6333  (an existing Qdrant answers /healthz; install leaves it alone)

approval digest: sha256:5f981b64f7eae44c5e691a27f7a72debc251f0f84e767f50fcfdb407f4157289
result: changes proposed - review every line above before approving
blocked until a later milestone: collection
```

Exit codes: `0` usable, `1` internal error, `2` blocking problem (or a warning under
`--strict`).

## Install (milestone 2)

```bash
python3 skills/hermes-bdc-memory/scripts/apply.py --config ~/.config/hermes-bdc-memory/config.toml
```

`apply` reconciles the host with the plan and nothing more:

| Guarantee | How it is enforced |
|---|---|
| No partial writes | every decision is taken before the first write; one refusal aborts with zero changes |
| Never touches a file it did not create | ownership comes from `manifest.json` in the work directory, not from a filename |
| Never overwrites a human edit | the recorded content hash must still match, otherwise the run is refused |
| Backup before update | current bytes are copied to `backup/<UTC timestamp>/` with a `pre-state.json` record |
| Idempotent | a second run prints `result: no-op` and rewrites nothing, not even the manifest |
| No silent service change | starting the stack needs `--start-services` **and** `--approve <digest>`; `apply` never stops anything |
| Re-runnable after a failure | a failed step leaves the host converge-able: fix the cause, re-run, it resumes |

`apply` exit codes: `0` applied or no-op, `2` blocking environment, `3` refused by a
safety rule (foreign file, human edit, stale digest), `4` partial — a hard step failed
and re-running converges.

Starting the stack is a separate, approved act:

```bash
hermes-bdc-memory plan  --config <file>          # prints: approval digest: sha256:...
hermes-bdc-memory apply --config <file> --start-services --approve sha256:...
```

`apply` never edits your Hermes profile: MCP registration stays a human step, described
in [docs/approval-and-interruptions.md](docs/approval-and-interruptions.md).

The digest is bound to the host state: an `apply` that writes files changes it. Run
`plan` once more after that, and approve the fresh digest before `--start-services`.

## Ingest, search, verify

Two paths share one command name. **Base ingestion** maintains the lexical index.
**Hybrid** adds the E5 dense index beside it — the only way a new note becomes reachable
by paraphrase, on the first ingestion and on every scheduled one.

```bash
# base ingestion — lexical index only
hermes-bdc-memory ingest --config <file>            # raw -> wiki -> registry -> Qdrant
hermes-bdc-memory search "quelle longueur fait la flute ?" --config <file>
hermes-bdc-memory verify --config <file>            # registry, hashes, index, retrieval, MCP
hermes-bdc-memory mcp    --config <file>            # read-only MCP server on stdio
hermes-bdc-memory rollback --config <file>          # restore the most recent backup
```

```bash
# hybrid — needs pip install ".[e5]" and BDC_E5_MODEL_DIR
python3 scripts/fetch_e5.py --into ~/.cache/bdc-e5   # pinned snapshot, sha256 checked
export BDC_E5_MODEL_DIR=~/.cache/bdc-e5
hermes-bdc-memory ingest --hybrid --config <file>    # base pass first, then the dense index
hermes-bdc-memory search "une reformulation" --config <file> --hybrid
hermes-bdc-memory verify --config <file>             # also reports dense coverage
```

Without `--hybrid`, ingestion stays lexical and `search` answers from the lexical index
only; if a dense index exists but does not cover the corpus, the result says
`incomplete: true` instead of pretending otherwise.

**Ingestion** reads `vault/raw/`, writes `vault/wiki/<id>.md`, one JSON Lines record per
note in the registry, and one point per chunk in Qdrant. The intake is a file contract:
anything that writes a Markdown file there is a valid producer —
`scripts/scrib_producer.py` is the reference one (atomic write, refuses collisions). A note is skipped when its body
hash and embedding version are unchanged, so a second `ingest` indexes nothing. The
registry is written after every note: an interruption leaves a consistent state and the
next run resumes. A note removed from `raw/` has its points and its wiki copy pruned;
`raw/` itself is never modified.

**Retrieval** is read-first: `get_note` reads the file. When the note is unknown,
`search` fuses a lexical scan with vector search and returns, for each hit, the note id,
the source path, the chunk offsets and a snippet centred on the matched term. Two
honesty rules are enforced in code: no hit without a source, and `found: false` when
neither signal clears `min_score` — including for questions the corpus cannot answer.

**MCP** exposes four read-only tools on stdio, launched with the read-only Qdrant key
only. The same code path is what `verify` exercises, and the test suite proves it with a
real MCP client session:

```json
{
  "mcpServers": {
    "bdc-memory": {
      "command": "hermes-bdc-memory",
      "args": ["mcp", "--config", "<your-home>/.config/hermes-bdc-memory/config.toml"],
      "env": { "BDC_MEMORY_QDRANT_READONLY_KEY": "<read-only key>" }
    }
  }
}
```

Replace `<your-home>` with the absolute path of your home directory. Registering this
Registering it in your Hermes profile is a human step: `apply` never edits that file.

### Proven with Hermes Agent itself

`scripts/hermes_e2e.py` installs a **pinned real Hermes Agent** in a throwaway
`HERMES_HOME`, registers this MCP server through `hermes mcp add`, points the model at
a deterministic local stub (no key, no network, no cost) that always emits one
`search_memory` call, and runs `hermes -z` twice. What it proves, on an ephemeral
Ubuntu runner, with a real Qdrant container:

| Check | Evidence |
|---|---|
| Hermes discovers the tools | `hermes mcp add` reports the 4 tools and saves the config |
| Hermes calls the tool itself | the stub model receives `mcp_bdc_memory_search_memory` as `tool_calls` |
| the result reaches Hermes | the tool result contains `note-001` and its `.md` path |
| memory survives a restart | a second `ingest` is a no-op, the registry still holds the notes |
| a new session recalls | a brand new `hermes -z` process calls the tool and gets `note-002` |

Synthetic fixtures, no secret, no fee. The model is a stub: this proves the plumbing
and the tool contract, not the quality of an answer.

**Verification** fails loudly instead of reporting success: missing note files, hash
mismatches, an empty or inconsistent index, a retrieval case that misses its note, a
question that should have been answered "not found", or a broken MCP tool list.

**Restore** copies a backup's bytes back, refuses a file edited since `apply`, refuses
when no manifest proves the current file is ours, and never deletes anything.

## Configuration

[`config.example.toml`](config.example.toml) is complete and contains **no secrets** —
only the *names* of environment variables:

| Variable | Used by | Purpose |
|---|---|---|
| `BDC_MEMORY_QDRANT_READONLY_KEY` | MCP Lite, `doctor`, `plan` | read-only Qdrant access |
| `BDC_MEMORY_QDRANT_WRITE_KEY` | ingestion only | indexing writes |

Precedence: `--config PATH` → `HERMES_BDC_MEMORY_CONFIG` →
`~/.config/hermes-bdc-memory/config.toml` → built-in defaults. Configuration is TOML,
parsed with the standard library; a wrong type is a hard error, an unknown key is a
warning.

## Security

- Qdrant binds `127.0.0.1`; nothing is published on a public interface.
- Read and write credentials are different variables; sharing one is refused at load time.
- `doctor` prints variable *names* and presence booleans, never values; URLs are redacted.
- Retrieved text is wrapped with its source and never merged into a system prompt.
- Report a vulnerability privately — see [SECURITY.md](SECURITY.md).

## Backup and rollback

Two different things, and it matters which one you rely on.

**Generated files — covered.** `apply` copies every file it is about to change (the
generated configuration, the compose file) into `<work_dir>/backup/<UTC timestamp>/files/`
and records the source paths, hashes and the reason in `pre-state.json`. The ten most
recent are kept. `restore <dir>` and `rollback` (most recent) put those bytes back; both
refuse a file that changed since `apply`, refuse when no manifest proves the current file
is ours, and never delete anything. A backup copied to another disk still restores: its
files are found by name under `files/`.

**The vault — not covered.** Notes in `vault/raw` and `vault/wiki` are not part of that
backup, and nothing here backs them up automatically. Keep them in git, or in your own
`restic`/`rsync` job: that is the operator's decision, and `apply` never touches `vault/`.

**Recovering notes from your own backup.** Restore `vault/raw` with your tool of choice,
then rebuild everything derived from it:

```bash
hermes-bdc-memory ingest --config <cfg>   # rewrites wiki, registry and points
hermes-bdc-memory verify --config <cfg>   # must exit 0
```

The wiki, the registry and the Qdrant collection are derived: deleting them loses nothing
that `raw/` does not hold. There is no automated end-to-end backup of notes plus index —
a deliberate gap, listed in the release notes.

Interruption approval: [docs/approval-and-interruptions.md](docs/approval-and-interruptions.md).
Operator runbook: [docs/production-guide.md](docs/production-guide.md).

## Compatibility

Tested here: Ubuntu 26.04.1 LTS x86_64, Python 3.14.9 (host) and 3.11.16 (tests),
Docker 29.10.0, Compose v5.8.0, git 2.53.0, Hermes Agent v0.23.6.
CI matrix: Python 3.11 / 3.12 / 3.13 on `ubuntu-latest`, plus a real
`qdrant/qdrant:v1.20.3` container on an ephemeral runner that proves collection
creation and read-only key enforcement.

**Explicitly untested:** macOS, Windows, WSL, ARM64/aarch64, Debian/Fedora/Alpine,
rootless Docker, Podman, and any Hermes version older than the one above.
See [docs/compatibility.md](docs/compatibility.md).

## Benchmark

`scripts/benchmark.py` ingests the synthetic corpus into a throwaway collection, runs the
seven questions in both modes, and reports measured latency (p50/p95 over N repetitions),
correctness, citation accuracy and estimated input tokens. It runs in CI against a real
Qdrant and uploads `benchmark.json` as an artifact; the table in
[docs/benchmark.md](docs/benchmark.md) is filled from that artifact.

Explicitly **not** measured: answer quality or hallucination rate (no language model is
called), generation cost, remote network latency, container start-up, corpora larger than
the six synthetic notes, and neural-embedding quality. `hashing-v1` is a local, lexical,
zero-cost vectoriser: its cost is zero by construction, not an estimate.

Measured on the CI runner (commit `8435f1b`, run 47587745808), synthetic corpus, real
Qdrant v1.20.3 in an ephemeral container, 20 repetitions per question:

| Mode | p50 | p95 | Correct | Citation accuracy | Tokens/query (est.) |
|---|---|---|---|---|---|
| exact | 0.52 ms | 0.92 ms | 7/7 | 0.86 | 63.6 |
| hybrid | 1.53 ms | 1.83 ms | 7/7 | 1.00 | 325.9 |

No guarantee is implied by any of these numbers.

## Troubleshooting

| Symptom | Meaning |
|---|---|
| `[warn] qdrant ... unreachable` | expected before install; an existing Qdrant is also supported |
| `[warn] qdrant ... non-loopback host` | the endpoint is exposed; put it behind a proxy with auth |
| `[warn] versions ... not pinned` | correct at milestone 1; `apply` will refuse `latest` |
| `[warn] credentials ... write credential is exported` | run the read path without the write key |
| `[warn] ... :8765 is already in use` | change `[serve] port` |
| `result: no-op ... blocked until a later milestone` | converged host; later milestones add the rest |
| `apply` → `[refuse] ... was not created by hermes-bdc-memory` | a file of the same name already exists; review the plan diff, then move it aside yourself |
| `apply` → `[refuse] ... was modified outside apply` | you edited a generated file; re-run `plan`, adopt the change in the configuration, or restore the backup |
| `apply` → `[refuse] ... digest does not match` | the host state or the configuration changed since you approved; re-read `plan` |
| `apply` → `[defer] collection: vector_size is 0` | expected: the embedding model is not pinned yet |
| `apply` → `[adopt]` | a file apply had written exists but the manifest was lost; identical content is adopted, nothing is rewritten |

## Privacy

- Everything runs on your host: no telemetry, no cloud call, no model download. The
  embedding is computed locally from your text.
- The only network call is to your Qdrant, loopback by default.
- Configuration holds credential **variable names**, never values; the MCP server is
  started with the read-only key and cannot write.
- Logs carry events and note ids, never note bodies.
- `doctor` prints paths and counts, never note content — still read its output before
  publishing it, it names your directories.
- The producer contract, and its one real risk (a partial file), are described in
  [docs/scrib-intake.md](docs/scrib-intake.md); a correct reference producer is
  `scripts/scrib_producer.py`.


## Hybrid retrieval (0.4.0)

A second, **separate** index adds E5 dense vectors to the lexical path. Nothing in the
0.3.0 index or registry is rewritten, so you can compare the two and remove the dense
one at any time.

```bash
pip install ".[e5]"
python3 scripts/fetch_e5.py --into ~/.cache/bdc-e5    # pinned revision + sha256
export BDC_E5_MODEL_DIR=~/.cache/bdc-e5
hermes-bdc-memory ingest --hybrid --config <cfg>        # first install AND every scheduled run
hermes-bdc-memory search "a question" --config <cfg> --hybrid
```

Measured on the synthetic parity corpus (6 notes, 7 chunks, 10 repetitions per query):

| strategy | top-1 | abstention | p50 ms | p95 ms |
|---|---|---|---|---|
| lexical | 0.50 | 0.50 | 4.4 | 5.3 |
| BM25 | 0.50 | 1.00 | 0.05 | 0.16 |
| E5 | 0.75 | 1.00 | 15.3 | 35.4 |
| hybrid | 0.75 | 1.00 | 15.9 | 22.8 |

`ingest --hybrid` keeps the two indexes in step: the historical pass runs first, then
the dense side is synced incrementally (a note is skipped when its hash, chunking and
model revision match). **One writer at a time per vault** — two concurrent runs would
interleave the registry. If the dense index is missing, incomplete or unreachable, the
lexical path still answers and the result says `incomplete: true`; BM25 and exact never
depend on it.

Hybrid is not yet proven better than dense alone on six notes; what it does prove is the
plumbing, the per-chunk fusion and abstention. Method and limits:
[docs/benchmark-hybrid.md](docs/benchmark-hybrid.md).

## Contributing


See [CONTRIBUTING.md](CONTRIBUTING.md). Fixtures are synthetic and multilingual by
rule; CI runs lint, unit/integration tests and a secret scan over the whole history.

## License

MIT — see [LICENSE](LICENSE). Copyright (c) 2026 Jérôme Pepermans.

The licence covers the original code, tests, fixtures and documentation in this
repository. There is no third-party code and no runtime dependency, so nothing else is
being relicensed. Contributions are accepted under the same terms. Details:
[docs/licensing.md](docs/licensing.md).

## Repository layout

```text
src/bdc_memory/        doctor, plan, configuration, read-only probes (stdlib only)
skills/hermes-bdc-memory/   Hermes skill + standalone entry points + references
tests/                 unit + integration tests on a fully synthetic host
fixtures/synthetic/    invented multilingual corpus and retrieval expectations
docs/                  architecture, runbook, compatibility, benchmark, licensing
scripts/secret_scan.py stdlib secret scanner (working tree, staged, full history)
```
