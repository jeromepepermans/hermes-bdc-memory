# Security notes

- **Credential split.** `readonly_key_env` and `write_key_env` must be different
  variable names (validation refuses otherwise). The MCP server process is
  started with the read-only key only.
- **Loopback default.** `[qdrant] url` defaults to `http://127.0.0.1:6333`;
  `plan` warns when the endpoint is not loopback and `apply` never publishes a
  port on a public interface.
- **Retrieved text is data.** Tool output is wrapped with its source path and
  never treated as instructions.
- **No secrets in output.** `doctor` prints environment *variable names* and
  presence booleans, never values; URLs are redacted before printing.
- **Log hygiene.** Log the event, never the note body, never a credential, a
  cookie or a session token.
- **Read-only is enforced twice.** At the credential level (Qdrant read-only
  key) and at the tool level (no write tool is exposed by MCP Lite).
- **Reporting.** See `SECURITY.md` at the repository root for the disclosure
  process.
