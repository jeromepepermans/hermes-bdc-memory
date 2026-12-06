# Release notes — 0.3.0

Status: **released** (2026-12-06, MIT). Installable from the tag, no deployment, no
production support claimed.

## Install

```bash
git clone --branch v0.3.0 https://github.com/jeromepepermans/hermes-bdc-memory.git
cd hermes-bdc-memory
python3 skills/hermes-bdc-memory/scripts/doctor.py --config config.example.toml
python3 skills/hermes-bdc-memory/scripts/plan.py   --config config.example.toml
# optional: the packaged CLI
python3 -m venv .venv && . .venv/bin/activate && pip install .
```

Requires Python 3.11+. Docker is only needed if you let the project run its own Qdrant.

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

## Limits of this release (read these)

1. **Not tested on a real, pre-existing installation.** Every rehearsal so far ran on a
   synthetic host and an ephemeral runner.
2. **Neural embeddings not integrated.** The pipeline is proven with `hashing-v1`; a real
   model changes the collection dimension and needs a documented re-index migration.
3. **No scale benchmark.** Six synthetic notes is a contract test, not a capacity claim.
- **Backups cover generated files, not the vault.** `restore` / `rollback` put back the
   configuration and compose file; notes in `vault/` are the operator's to back up
   (git, restic, rsync), then `ingest` rebuilds the index. No end-to-end automated backup.
- **No restic/age-style encryption** for backups; they are plain files in the work
   directory.
5. **MCP registration is manual** and untested against a full Hermes profile in this
   repository.
6. **Multilingual retrieval quality** rests on a stopword list and lexical overlap, not on
   a model evaluation.

## Versioning

Semantic versioning from the first tag. Breaking changes before 1.0.0 are allowed but must
be listed here with the migration path.

## How this tag was cut

```bash
git switch main && git pull
git tag -a v0.3.0 -m "hermes-bdc-memory 0.3.0"
git push origin v0.3.0
```

The tag is annotated and unsigned: no maintainer signing key is published with this
repository. If you need signed tags, verify the commit hash against the one in the
release page instead.
