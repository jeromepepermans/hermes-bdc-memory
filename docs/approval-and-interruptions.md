# Approving a service interruption

An **interruption** is any step an installation takes that stops, restarts or
reconfigures something another human or agent may be using right now:

- starting or recreating the Qdrant container;
- editing the Hermes configuration, which makes the MCP client reconnect;
- switching the active profile (collection, vault, MCP server name);
- stopping or restarting ingestion.

## The rule

`apply` never performs an interrupting step on its own. The sequence is fixed:

1. **Plan.** `plan` prints every interruption, in plain language, and an approval
   digest — `sha256:` over the exact component list it proposes.
2. **Explain.** The agent quotes the interruption and states three things: what stops,
   what remains available, and how to go back.
3. **Approve.** The human answers in the session, in their own words, naming the
   digest. Example: *"approved: stop qdrant, digest sha256:5f98…"*.
4. **Apply.** `apply --approve <digest>` proceeds only if the digest matches a plan
   recomputed against the current host state.

The digest is computed from the plan, and the plan reflects the host state. Creating the
configuration and compose files therefore changes the digest: run `plan` again *after*
the file-changing `apply`, and approve that last plan before asking for
`--start-services`. Approving a digest from before an apply is refused, by design.

## Why a digest and not a yes/no

A yes/no answer can be replayed against a different plan. A digest is bound to the
exact diffs the human read: change one line of configuration and the digest changes,
so the earlier approval is void. The agent cannot "reuse" consent.

## What counts as approval

- An explicit sentence naming the interruption and the digest.
- A recorded operator procedure with a signed-off change ticket that quotes the digest.

## What does not count

- "ok" given before the plan was shown.
- Silence, or a question interpreted as consent.
- An approval for a previous plan with a different digest.
- An agent deciding on the human's behalf — ever.
- "Just try it" while a production service is in use.

## Availability during an interruption

| Interruption | Down | Still works |
|---|---|---|
| Qdrant container restart | hybrid search (seconds) | direct reads, exact search |
| MCP client reconnect | tool list in the running session | everything else |
| Profile switch | hybrid search and MCP until reconnected | notes on disk |
| Ingestion stop | index freshness | reads, search on the existing index |

Retrieval degradation must be reported honestly ("hybrid search unavailable"), never
silently replaced by a guess.

## Rehearsal

A rehearsal is the same sequence on a copy: `doctor` → `plan` → approval → `apply` →
`verify` → `restore` → `rollback`. A clean install and an existing installation follow
the identical procedure; only the plan content differs.

## Recording

For each approved interruption, record: date and time, digest, what was interrupted,
who approved, duration, and the restore point used. This project keeps that record in
the operator's own runbook, not in the repository.
