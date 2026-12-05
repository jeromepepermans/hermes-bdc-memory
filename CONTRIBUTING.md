# Contributing

Thanks for considering a contribution. This project is small on purpose: read the
scope before writing code.

## Ground rules

1. **Synthetic data only.** Never add real notes, real hostnames, real IP
   addresses, real names, tokens or logs — not in tests, not in fixtures, not in
   docs. Every fixture carries `SYNTHETIC`.
2. **No runtime dependencies.** The tool is standard-library Python. A new runtime
   dependency needs a written justification in the pull request and a licence check.
3. **Both languages move together.** A user-facing change updates `README.md` *and*
   `README.fr.md`. Same for `docs/` when the change is architectural.
4. **Read-only means read-only.** `doctor` and `plan` must never write, start, stop
   or pull anything. Tests enforce this with a tree snapshot.
5. **No secrets, ever.** No token, key, password or private URL in a commit, a test,
   a fixture or an issue.

## Development setup

```bash
git clone https://github.com/jeromepepermans/hermes-bdc-memory.git
cd hermes-bdc-memory
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"

ruff check .
pytest -q
python3 scripts/secret_scan.py --history
```

## What CI runs

- `ruff check` (lint) on Python 3.11, 3.12 and 3.13.
- `pytest` — unit and integration tests against a fully synthetic host.
- `python3 scripts/secret_scan.py --history` — scans every commit, including the
  initial one, plus docs and fixtures.

A pull request that adds a dependency, a network call in a test, or a non-synthetic
fixture will be asked to change.

## Commits and pull requests

- One subject per commit; `feat:`, `fix:`, `test:`, `docs:`, `chore:` prefixes.
- Describe the *observable* change, not the process: "plan diffs the compose file"
  beats "worked on plan".
- State what you actually ran. If something is untested, say so in the pull request
  and in the code comment — an honest gap is acceptable, a silent one is not.
- Do not bump versions or edit `CHANGELOG.md` unless the maintainer asks.
- By opening a pull request you agree that your contribution is licensed under the
  MIT licence in [LICENSE](LICENSE), without additional terms.

## Reporting a bug

Include the command, the exit code, and `doctor --json` output **after removing
paths and host names you do not want public**. Never include vault content.

## Security issues

Do not open an issue: see [SECURITY.md](SECURITY.md).
