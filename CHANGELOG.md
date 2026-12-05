# Changelog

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
