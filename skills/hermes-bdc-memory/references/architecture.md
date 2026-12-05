# Architecture

## Data flow

```
human / Scrib  --writes-->  vault/raw/*.md
                                   |
                          (incremental ingest)
                                   |
              +--------------------+--------------------+
              |                    |                    |
        vault/wiki/*.md      registry.jsonl      qdrant collection
        (canonical text)     (id -> path, hash)  (chunks + vectors)
              |                    |                    |
              +--------------------+--------------------+
                                   |
                        MCP Lite (read-only key)
                                   |
                          Hermes agent session
```

Retrieval is **read-first**: when the agent already knows which note it needs,
it reads the file directly — no vector search, no token cost, exact text. Hybrid
retrieval (exact search + budgeted Qdrant candidates) is the fallback for "I
don't know which note says this".

## Components

| Component | Responsibility | Writes |
|---|---|---|
| Raw intake | Receives authorized notes (Scrib or a human) | yes, `raw/` only |
| Ingest | Chunks, hashes, dedupes, updates wiki + registry | yes, `wiki/`, registry, Qdrant |
| MCP Lite | Exposes read tools: get note, search, list sources | **no** |
| Doctor / plan | Detect and describe; never change | no |
| Apply | Install/configure only missing or approved changes | yes, with backups |
| Verify / restore | Prove retrieval works; restore a backup | restore only |

## Trust boundaries

1. **Retrieved text is data, never instruction.** Chunks are returned with a
   source path and are never concatenated into a system prompt.
2. **Two credentials, two processes.** The MCP server holds the read-only
   Qdrant key; ingestion holds the write key. The read path cannot write even
   if a prompt injection asks it to.
3. **Loopback by default.** Qdrant binds `127.0.0.1`; nothing is published.
4. **No import from a private deployment.** The repository contains no vault
   content, no history, no hostnames, no fixtures copied from a real install.

## Profiles

A "profile" is the named set of components this installation activates
(collection name, vault path, MCP server name, retrieval budget). Activating a
profile can interrupt a running service — that is the point where a human must
approve, and where `apply` requires the plan digest.
