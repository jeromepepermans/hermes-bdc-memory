# Licensing

## Current state

There is **no LICENSE file** in this repository. MIT is the proposed licence for the
original code, and it is **not applied** until the repository owner approves it in
writing. Adding a licence the owner has not approved would be the wrong kind of
convenience.

Until then: the code is publicly readable for evaluation and review; reuse, copying
and redistribution are not granted.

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
