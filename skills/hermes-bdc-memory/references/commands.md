# Commands

## doctor

Read-only detection. Exit `0` usable, `2` blocking problem.

Checks: `config`, `os`, `python`, `git`, `docker_cli`, `docker_daemon`,
`compose`, `qdrant`, `credentials`, `hermes_home`, `hermes_cli`, `vault`,
`intake`, `registry`, `work_dir`, `ports`, `disk`, `versions`.

```json
{
  "tool": "hermes-bdc-memory",
  "command": "doctor",
  "summary": {"ok": 12, "warn": 5, "fail": 0, "skip": 1},
  "checks": [{"id": "qdrant", "status": "warn", "detail": "...", "hint": "...", "data": {}}]
}
```

## plan

Dry run. Prints, per component: state (`present`, `missing`, `external`,
`conflict`, `pending`), one line per proposed action (`create`, `modify`,
`skip`, `blocked`, `manual`), a unified diff for every file it would write,
backup targets, interruption points, and a `sha256:` approval digest.

`apply` (milestone 2) takes that digest as `--approve <digest>`; a plan
recomputed against a different host state produces a different digest, so a
stale approval cannot be replayed.

## apply

Reconciles the host with the plan. Prints one line per file (`create`, `update`,
`skip`), the backup directory, any `refuse`/`error`/`defer` line, and a result
(`applied`, `no-op`, `refused`, `partial`).

Order of operations: rebuild the plan → decide every write (no side effects) →
refuse on the first conflict → back up → write files and layout → create the
collection if a vector size is pinned and Qdrant answers → write the manifest.

`--approve <digest>` is checked when given (a stale digest is refused) and is
mandatory with `--start-services`. `--keep-backups N` bounds the backup retention.

## ingest

Reads `vault/raw`, writes `vault/wiki/<id>.md`, the registry and one Qdrant point per
chunk. Skips a note whose body hash and embedding version are unchanged; writes the
registry after every note so an interruption resumes cleanly; prunes notes that
disappeared from `raw` (their points and wiki copy only). Refuses to run while
`[index] vector_size` is 0 and refuses a collection whose dimension differs.

## search

`search "question"` fuses a lexical scan with vector search. Every hit carries the note
id, the source path, the chunk offsets and a snippet centred on the matched term. Returns
`found: false` when neither signal clears `[retrieval] min_score`. `--exact` skips the
vector call; a dead Qdrant makes the result `degraded` but not wrong.

## mcp

Newline-delimited JSON-RPC 2.0 on stdio. Tools: `search_memory`, `get_note`,
`list_sources`, `memory_status`. Read-only Qdrant client only; no tool can write; the
note text is returned as data with an explicit notice.

## verify

Checks the registry, the wiki hashes, the point count, the retrieval cases (including the
deliberately unanswerable ones) and an in-process MCP call. Exit 2 on any failure. Use it
after every ingestion, not after every change of mood.

## restore / rollback

`restore <dir>` or `rollback` (most recent backup) copies the recorded bytes back. Refuses
a file that changed since apply, refuses when no manifest proves ownership, never deletes
and never touches `raw/`.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | success, usable host, no-op plan, or applied |
| 1 | unexpected internal error |
| 2 | blocking problem: doctor failure, strict warning, unreadable configuration |
| 3 | refused by a safety rule: foreign file, human edit, stale digest, collection mismatch |
| 4 | partial: a hard step failed; fixing the cause and re-running converges |
