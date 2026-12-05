# Compatibility

## Tested

| Item | Version | Where |
|---|---|---|
| OS | Ubuntu 26.04.1 LTS, x86_64 | reference host |
| Python | 3.14.9 (host), 3.11.16 (tests) | reference host |
| Docker Engine | 29.10.0 | reference host |
| Docker Compose | v5.8.0 (plugin) | reference host |
| git | 2.53.0 | reference host |
| Hermes Agent | v0.23.6 (2026.9.24, stable) | reference host |
| Qdrant | existing instance answering `/healthz` | reference host |

CI matrix (`.github/workflows/ci.yml`): Python **3.11, 3.12, 3.13** on
`ubuntu-latest`, lint + tests + full-history secret scan. Results are visible in the
Actions tab of the public repository.

## Explicitly untested

- macOS (Intel and Apple Silicon), Windows, WSL.
- ARM64 / aarch64 hosts, Raspberry Pi.
- Debian, Fedora, Alpine, CentOS/RHEL, and any non-Ubuntu Linux.
- Rootless Docker, Podman, Docker Desktop.
- Kubernetes and any orchestrator.
- Hermes Agent versions older than v0.23.6.
- Multistore / multi-tenant deployments.

If you run it elsewhere, say so in an issue with the measured result: an honest
"works on Fedora 42" is useful, an unverified claim is not.

## Version pinning policy

- The Qdrant image tag stays **empty** until an image has been tested end to end with
  the ingestion pipeline. `doctor` reports the empty pin, `plan` marks the stack and
  the collection as blocked, and `apply` will refuse to pull an unpinned image.
- The embedding model is pinned at the same time, because the collection's vector size
  depends on it. Changing the model means a new collection and a full re-index — that
  will be documented as a migration, not a silent upgrade.
- Python support follows the CI matrix; dropping a version is a minor release.

## Data formats

- Notes: CommonMark Markdown with optional YAML frontmatter, read by the pipeline as
  text (frontmatter keys `id`, `lang`, `title`, `tags`, `synthetic` are recognised).
- Registry: JSON Lines, one record per note, keyed by id with a content hash.
- Configuration: TOML.
- No proprietary or binary format is introduced by this project.
