# Approving a service interruption

An "interruption" is any step that stops, restarts or reconfigures something a
human or another agent may be using right now: starting/recreating the Qdrant
container, editing the Hermes configuration so the MCP client reconnects,
switching the active profile, restarting ingestion.

## Rule

`apply` never performs an interrupting step on its own. The sequence is:

1. `plan` prints each interruption and the plan digest.
2. The agent quotes the interruption to the human: what stops, what stays
   available, expected duration, rollback.
3. The human answers in their own words, in the session, naming the digest —
   for example: "approved: stop qdrant, digest sha256:1f3c…".
4. Only then does `apply --approve <digest>` proceed. A different digest, a
   different host state, or silence means no.

## What the agent must not do

- Treat "ok" said before the plan as approval for a later, different plan.
- Reuse an approval after the plan changed (new diff = new digest).
- Restart anything to "see if it works" — rehearse on a synthetic vault first.
- Approve on the human's behalf, or infer consent from silence.

## Dry-run rehearsals

Both a clean install and an existing installation are rehearsed the same way:
`doctor`, `plan`, human approval, `apply`, `verify`, `restore`, `rollback` — on
a copy of the vault, never on the live one.
