# The raw intake: what "Scrib writes into raw/" actually means

There is no Scrib API call in this project. The intake is a **file contract**, and
Scrib is one authorized producer among others (a human dropping a file is another).

## The contract

A note is a file whose extension is listed in `[intake] extensions` (default
`.md`, `.markdown`, `.txt`), placed anywhere under `[paths] raw`. It becomes a note
when it has:

- an optional YAML frontmatter block with `id`, `title`, `lang`, `tags`;
- a body (Markdown);
- an identifier: the `id` field, or the file name without its extension.

Rules the code enforces:

| Situation | Behaviour |
|---|---|
| a file appears in `raw/` | indexed on the next `ingest`, wiki copy written |
| the same file is written twice unchanged | no-op (`unchanged`), nothing re-indexed |
| the file content changes | re-indexed, old points removed first, no duplicates |
| the file disappears | points and wiki copy pruned; `raw/` is never touched |
| a binary or unknown extension | ignored |
| two files with the same `id` | `ingest` refuses and names both files |

Ingestion is pull-based: nothing watches the directory, nothing pushes. You run
`ingest` (or a cron job does), and the difference between `raw/` and the registry
is what gets applied.

## What is verified, and how

- `tests/test_ingest.py` — first pass, no-op re-run, re-index, prune, dry run,
  resume after a failure.
- `tests/test_workflow.py::test_the_raw_intake_contract_is_a_file_drop` — a dropped
  `.md` is ingested, a binary is ignored, and the same drop twice is a no-op.
- `scripts/hermes_e2e.py` — a fresh empty vault indexes zero notes, then one dropped
  file indexes exactly one.

In all of these the producer is a **fixture**: the test copies a synthetic note into
`raw/`. That is exactly what Scrib does at the filesystem level, and nothing more.

## Fixture vs real Scrib

| | Fixture (tested) | Scrib réel (not tested here) |
|---|---|---|
| Producer | `shutil.copy2` in a test | a Scrib job on the operator's machine |
| Path | temporary vault | `[paths] raw` of a real installation |
| Content | synthetic notes, marked `SYNTHETIC` | the operator's own notes |
| Frequency | one shot | whatever the Scrib job does |
| Failure modes | none | job crash mid-write, partial file, encoding, permissions |

A partial write is the one real risk this design exposes: Scrib writes a file, and
`ingest` could read it before it is complete. Mitigations, in order of preference:
have Scrib write to a temporary name and rename atomically, run `ingest` after the
job reports success, or keep the file out of the extensions list until it is final.
None of these is implemented here, because doing it silently would hide the problem.

## What would make "Scrib réel" verified

1. A Scrib job on a real host writing into a real `raw/` directory.
2. One `ingest` after a normal Scrib run, plus one after a deliberate interruption.
3. A check that `registry.jsonl` contains exactly the notes expected, with hashes.

That requires the operator's Scrib installation. It is out of scope for this
repository and it is listed as untested in `docs/compatibility.md`.
