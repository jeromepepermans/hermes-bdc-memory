# Licensing

## Current state

MIT, granted by the repository owner for this repository only
(`jeromepepermans/hermes-bdc-memory`). The canonical text is [LICENSE](../LICENSE):

```text
MIT License

Copyright (c) 2026 Jérôme Pepermans
```

The licence is declared in three places that must stay consistent — `LICENSE`,
`pyproject.toml` (`license` + the OSI classifier) and the READMEs — and
`tests/test_license.py` fails if they drift apart.

The grant is scoped to this public repository. It does not extend to any other
repository, private or public, of the same owner.

## Originality

- All code, tests, fixtures and documentation in this repository were written for this
  project, in a clean-room checkout, from scratch.
- No file, fixture, configuration, log, snapshot or commit was copied from any private
  knowledge base or private repository. `tests/test_safety.py` enforces that no private
  marker ever appears in the tree.
- The synthetic corpus is invented; see `fixtures/synthetic/README.md`.

## Dependencies

| Dependency | Scope | Licence | Notes |
|---|---|---|---|
| Python standard library | runtime | PSF-2.0 | no runtime third-party code |
| pytest 8.3.4 | development | MIT | pinned in `pyproject.toml` `[dev]` |
| ruff 0.9.6 | development | MIT | pinned in `pyproject.toml` `[dev]` |
| actions/checkout, actions/setup-python | CI | MIT | GitHub-maintained actions |

Runtime dependencies: **none**. If a dependency is ever added, its licence, version and
the reason are recorded here before the pull request is merged.

## Third-party names

Hermes Agent, Qdrant, Obsidian, Scrib, Docker, GitHub and any other product name are
trademarks of their respective owners and are used descriptively. This project is not
affiliated with, endorsed by, or supported by any of them.

## Attributions

None required at this stage: no third-party code, data, or asset is embedded.
