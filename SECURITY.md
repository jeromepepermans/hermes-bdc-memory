# Security policy

## Supported versions

Only the latest tagged release is supported. The project is at milestone 1
(0.1.0): it ships read-only detection and a dry-run plan, so the attack surface is
small by construction — there is no network service, no write path and no
credential handling yet.

| Version | Supported |
|---|---|
| 0.1.x | yes (read-only commands only) |
| < 0.1 | no |

## Reporting a vulnerability

Use GitHub's private vulnerability reporting on this repository
(**Security → Report a vulnerability**). Do not open a public issue for a
vulnerability, and do not include credentials, vault content or personal data in
any report.

Please include: affected version, operating system, the command you ran, what you
expected, and what happened. A proof of concept is welcome if it contains no real
data.

Expect an acknowledgement within a few days. This is a small, single-maintainer
project: there is no bug bounty and no guaranteed fix window.

## Security model

- **Two credentials, two processes.** `readonly_key_env` and `write_key_env` must be
  different variables; loading a configuration where they collide is refused. The
  MCP read path is started with the read-only key only.
- **Loopback by default.** Qdrant binds `127.0.0.1`. `plan` warns when the configured
  endpoint is not loopback; nothing in this repository publishes a port publicly.
- **Read-only commands are read-only.** `doctor` performs one HTTP `GET` on the
  configured `/healthz` and reads file metadata; `plan` only reads. Tests prove the
  tree is byte-identical before and after both commands.
- **Retrieved text is data.** Tool output is returned with its source path and is
  never concatenated into a system prompt or interpreted as instruction.
- **No secrets in output.** Only variable names and presence booleans are printed;
  URLs are stripped of credentials and query strings.
- **Log hygiene.** Log the event, never the note body, a credential, a cookie or a
  session token.

## Hardening checklist for an operator

1. Keep Qdrant on `127.0.0.1`; if it must be remote, put it behind a reverse proxy
   with authentication and TLS, and treat the network as untrusted.
2. Give the read path its own key that is read-only at the Qdrant level, not only by
   convention in this code.
3. Run the MCP server under a user that cannot write the vault.
4. Keep the vault in git so every ingestion is reviewable and reversible.
5. Never paste vault content or `doctor --json` output into a public issue without
   reading it: it contains paths and host names, never note bodies.

## Out of scope

- Vulnerabilities in Qdrant, Docker, Hermes Agent, or the host OS: report them to
  their respective projects.
- Content-level risks in notes that a human authorized (e.g. a note containing a
  prompt injection) are handled by the read-path design, not by sanitising notes.
