# Production runbook (draft)

**This runbook is incomplete on purpose.** Only the steps marked *available* are
implemented at milestone 1. Everything else describes the procedure the project
commits to, and is not yet executable. Do not treat this file as an installation
guide for a live system.

## 0. Pre-flight (available)

```bash
python3 skills/hermes-bdc-memory/scripts/doctor.py --config <config.toml> --json > /tmp/doctor.json
python3 skills/hermes-bdc-memory/scripts/plan.py --config <config.toml> > /tmp/plan.txt
```

Read every `warn` and `fail` line. Record the approval digest from `plan.txt`.
Expected warnings on a clean host: unreachable Qdrant, unpinned versions, missing
vault.

## 1. Rehearse (available)

1. Copy the vault to a scratch directory (`rsync -a --delete`).
2. Point a copy of the configuration at the copy.
3. Run `doctor`, then `plan`.
4. Do not proceed until you can explain every proposed change.

## 2. Install (available — milestone 2)

```bash
hermes-bdc-memory apply --config <config.toml>
```

What it does, in order:

1. Rebuilds the plan and refuses if the host state disagrees with it (foreign file,
   human edit, conflicting collection).
2. Copies every file it is about to change into `<work_dir>/backup/<timestamp>/`.
3. Creates the work directory layout (`config`, `state`, `state/qdrant`, `corpus`,
   `logs`, `backup`), writes the generated configuration and, when no Qdrant answers,
   the loopback-only compose file.
4. Creates the collection only when `[index] vector_size` is pinned, a write credential
   is present and Qdrant answers; otherwise the step is reported as deferred.
5. Writes the manifest, which is what makes the next run a no-op.

It does **not** start anything. Start the stack as a separate, approved act:

```bash
hermes-bdc-memory apply --config <config.toml> --start-services --approve <digest>
```

A refused run exits `3` and writes nothing. A partial run exits `4`; fix the cause and
re-run — `apply` converges.

## 3. Activate the profile (planned — milestone 2)

Editing the Hermes configuration makes the MCP client reconnect. That is an
interruption: quote it, get approval, then apply. See
[approval-and-interruptions.md](approval-and-interruptions.md).

## 4. Ingest and verify (available — milestone 3)

```bash
hermes-bdc-memory ingest --config <config.toml>     # incremental, resumable
hermes-bdc-memory verify --config <config.toml>     # exits 2 if anything is off
```

1. `ingest` requires a pinned `[index] vector_size`. Without it, it refuses rather than
   guessing a dimension.
2. `verify` checks the registry, every note hash, the point count, the retrieval cases
   (including two deliberately unanswerable questions) and an in-process MCP call.
3. In a **new** MCP client session (or a new Hermes session once registered), ask a
   question answered by a known note: the answer must carry the note path.
4. Ask a question the corpus cannot answer: the answer must be "not found".
5. Remove the note from `raw/`, re-run `ingest`: the point and the wiki copy disappear,
   the answer flips to "not found", and no stale citation survives.

## 5. Backup (planned — milestone 3)

Back up: the vault (git remote + archive), the registry, the compose file, the
generated configuration, and the Hermes configuration. The Qdrant volume is
disposable: it is rebuilt from Markdown.

## 6. Restore and rollback (planned — milestone 3)

```text
hermes-bdc-memory restore <archive>     # restores files, never deletes notes
hermes-bdc-memory rollback <timestamp>  # returns to the recorded pre-apply state
```

Both must be rehearsed on a copy before they are used on a live system, and neither
may erase note data that exists only in the live vault.

## 7. Incident response

| Symptom | First action |
|---|---|
| Retrieval returns nothing after install | `doctor`, then check the collection exists and the read key is the read-only key |
| Badge/metadata stale in an agent answer | re-read the note path directly; the index may lag |
| Ingestion loop | stop ingestion (do not delete the vault), inspect the registry tail |
| Suspected credential leak | rotate both keys, invalidate the read key in Qdrant, restart the MCP server |

## Log locations (planned)

`<work_dir>/logs/` — one file per component, structured fields
(`timestamp, level, event, note_id, message`), no note bodies and no credentials.
Retention is configured, not infinite.
