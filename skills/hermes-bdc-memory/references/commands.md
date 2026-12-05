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

## Exit codes

| Code | Meaning |
|---|---|
| 0 | success, usable host, or no-op plan |
| 1 | unexpected internal error |
| 2 | blocking problem: doctor failure, strict warning, unreadable configuration |
