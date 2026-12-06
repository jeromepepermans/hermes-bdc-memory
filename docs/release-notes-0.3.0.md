# Release notes — 0.3.0 (prepared, not tagged)

Status: **prepared**. No tag, no GitHub release, no deployment. This file records what a
0.3.0 release would contain and what still blocks it.

## What would ship

- `doctor`, `plan`, `apply`: detection, dry-run planning, idempotent install with backups,
  ownership and drift protection, opt-in service start behind an approval digest.
- `ingest`: raw → wiki → registry → Qdrant, incremental and resumable, with pruning.
- `search`: exact + vector fusion, mandatory sources, `found: false` when the corpus has
  no answer, context budget, stale-file flag.
- `mcp`: read-only stdio server (`search_memory`, `get_note`, `list_sources`,
  `memory_status`), proven with a real MCP client session.
- `verify`: registry, hashes, point count, retrieval cases, MCP probe; exit 2 on failure.
- `restore` / `rollback`: backup bytes restored, refusals when ambiguous, never deletes.
- Bilingual README, architecture, runbook, compatibility matrix, benchmark methodology and
  a measured table produced by CI.
- MIT licence.

## What still blocks a release

1. **Not tested on a real, pre-existing installation.** Every rehearsal so far ran on a
   synthetic host and an ephemeral runner.
2. **Neural embeddings not integrated.** The pipeline is proven with `hashing-v1`; a real
   model changes the collection dimension and needs a documented re-index migration.
3. **No scale benchmark.** Six synthetic notes is a contract test, not a capacity claim.
4. **No restic/age-style encryption** for backups; they are plain files in the work
   directory.
5. **MCP registration is manual** and untested against a full Hermes profile in this
   repository.
6. **Multilingual retrieval quality** rests on a stopword list and lexical overlap, not on
   a model evaluation.

## Versioning

Semantic versioning from the first tag. Breaking changes before 1.0.0 are allowed but must
be listed here with the migration path.

## How to cut the tag (when approved)

```bash
git switch main && git pull
git tag -s v0.3.0 -m "hermes-bdc-memory 0.3.0"
git push origin v0.3.0
```

Not done: the owner has not approved a release, and a tag would make the "not release
ready" warning above false.
