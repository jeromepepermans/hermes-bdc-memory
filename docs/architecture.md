# Architecture

## Goal

One durable, self-hosted place where an agent can (a) read a note it already knows,
(b) find a note it does not know, and (c) always say where the text came from — without
a cloud service, without a vector database it cannot inspect, and without a write
credential on the read path.

## Data flow

```mermaid
flowchart TB
    subgraph intake [Authorized intake]
        H[human] --> RAW[vault/raw/]
        S[Scrib] --> RAW
    end
    subgraph ingest [Incremental ingest - holds the write key]
        RAW --> CH[chunk + hash + dedupe]
        CH --> WIKI[vault/wiki/*.md]
        CH --> REG[registry.jsonl]
        CH --> Q[(Qdrant collection)]
    end
    subgraph read [Read path - read-only key]
        Q --> MCP[MCP Lite]
        WIKI --> MCP
        REG --> MCP
        MCP --> A[agent session]
    end
```

## Design decisions

| # | Decision | Why |
|---|---|---|
| D1 | Markdown is the source of truth; Qdrant is a derived index | Rebuildable: deleting the collection loses nothing. Notes stay readable without any tool. |
| D2 | Registry keyed by note id + content hash | Idempotent ingestion: an unchanged note is skipped, a changed note is re-indexed, a deleted note leaves no orphan vector. |
| D3 | Read-first retrieval | Most agent questions target a known file. Direct reads are exact, free and citable; vector search is the fallback, not the default. |
| D4 | Separate read/write credentials | A compromised or prompt-injected read path cannot mutate the index. Enforced in configuration validation, not by convention. |
| D5 | Loopback by default | A local-only service cannot be scanned from the internet; exposing it is an explicit, documented decision. |
| D6 | Plan digest before interruption | Restarts are disruptive and non-obvious; a hash of the exact plan makes approval specific and non-replayable. |
| D7 | Structured logs, no content | Debugging needs events and identifiers, never note bodies or secrets. |
| D8 | Synthetic fixtures only | CI must never need a real vault; a leak in a fixture is obvious by construction. |

## Components

| Component | Milestone | Reads | Writes |
|---|---|---|---|
| `doctor` | 1 ✓ | host, paths, ports, `/healthz` | nothing |
| `plan` | 1 ✓ | same, plus current file contents | nothing (except `--output`) |
| `apply` | 2 ✓ | plan, current files, manifest | config, compose file, manifest, backup copies |
| Qdrant client | 2 ✓ | `/healthz`, collection config, points, search | one collection, created once |
| ingest | 3 ✓ | `vault/raw`, registry | wiki, registry, Qdrant points |
| MCP Lite | 3 ✓ | Qdrant (read-only key), wiki, registry | nothing |
| `verify` | 3 ✓ | everything above | nothing (read-only) |
| `restore` / `rollback` | 3 ✓ | backup archive, manifest | restored files, manifest |

## Proven behaviour (0.3.0)

| Property | Test |
|---|---|
| Re-ingesting an unchanged vault indexes nothing | `test_ingest.py::test_second_ingest_is_a_no_op` |
| A changed note does not duplicate its points | `test_ingest.py::test_changed_note_is_reindexed_without_duplicates` |
| A removed note is pruned from index and wiki, never from raw | `test_ingest.py::test_removed_note_is_pruned` |
| A failure mid-ingestion keeps earlier notes committed | `test_ingest.py::test_registry_is_resumable_after_a_partial_failure` |
| Seven synthetic questions, two without an answer | `test_search.py::test_every_fixture_question_behaves` |
| A hit never exists without a source path | `test_search.py::test_hits_always_carry_a_source` |
| A dead Qdrant degrades, it does not lie | `test_search.py::test_unavailable_qdrant_degrades_instead_of_failing` |
| A real MCP client can search and gets the path | `test_mcp.py::test_a_real_mcp_client_session` |
| The read-only key cannot create a collection | `test_live.py::test_live_read_only_key_cannot_write` (CI, real Qdrant) |

## Retrieval contract

```text
get_note(path)                 -> exact file text + path
search_exact(query)            -> matching notes with line ranges
search_hybrid(query, budget)   -> ranked chunks, each with path + score + budget used
list_sources()                 -> note ids, paths, updated_at
```

Rules:

1. Every result carries a source path. No path, no result.
2. If the corpus has no answer, the tool says so; it never synthesises one.
3. Retrieved text is wrapped and labelled as untrusted data.
4. The total returned text respects `retrieval.context_budget_tokens`.

## Profiles

A profile is the named combination of vault path, collection, MCP server name and
retrieval budget that an installation activates. Two profiles can coexist (e.g. one
per workspace) as long as collections and ports differ. Activating a profile is an
interrupting step: see [approval-and-interruptions.md](approval-and-interruptions.md).

## Failure modes and intended behaviour

| Failure | Intended behaviour |
|---|---|
| Qdrant down | reads still work from Markdown; hybrid search reports degraded, never invents |
| Ingestion interrupted mid-run | registry and collection stay consistent because each note is committed by hash; a re-run resumes |
| Note deleted | registry entry removed, vectors deleted, no orphan |
| Collection deleted | rebuilt from Markdown; no data loss |
| Wrong/missing sources | `verify` fails loudly instead of reporting success |

None of these are implemented yet beyond detection and planning; they are the
acceptance criteria for milestones 2 and 3.
