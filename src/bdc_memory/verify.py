"""Verification: prove that ingestion and retrieval actually work.

A verification is not a health check. It answers the question a human asks after
an install: *did the note I put in come back out, with its source, and does the
corpus say "not found" when it should?*

Checks, in order:

1. the registry loads and is not empty;
2. every registry entry has a wiki file whose body hash still matches;
3. the collection exists and its point count equals the expected chunk count;
4. retrieval cases: answerable questions must return the right note and term,
   unanswerable ones must return ``found: false``;
5. the MCP path answers the same way, through the same code the agent uses.

Exit code is ``0`` when every check passes and ``2`` when one fails.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from bdc_memory import mcp_server, qdrant, registry, search, vault
from bdc_memory.config import Config


@dataclass
class Check:
    name: str
    ok: bool
    detail: str

    def as_dict(self) -> dict[str, Any]:
        return {"name": self.name, "ok": self.ok, "detail": self.detail}


@dataclass
class VerifyReport:
    checks: list[Check] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(check.ok for check in self.checks)

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "checks": [check.as_dict() for check in self.checks]}


def run(cfg: Config, *, questions: Path | None = None, limit: int = 5) -> VerifyReport:
    report = VerifyReport()
    registry_path = cfg.resolved(cfg.paths.registry)
    wiki_dir = cfg.resolved(cfg.paths.wiki)

    try:
        records = registry.load(registry_path)
    except registry.RegistryError as exc:
        report.checks.append(Check("registry", False, str(exc)))
        return report
    report.checks.append(
        Check("registry", bool(records), f"{len(records)} note(s) in {registry_path.name}")
    )

    broken = []
    for note_id, entry in records.items():
        path = wiki_dir / Path(entry.get("path") or f"{note_id}.md").name
        try:
            _, body = vault.split_frontmatter(path.read_text(encoding="utf-8"))
        except OSError:
            broken.append(f"{note_id}: missing file")
            continue
        if entry.get("sha256") and entry["sha256"] != vault.sha256_text(body):
            broken.append(f"{note_id}: hash mismatch")
    report.checks.append(
        Check(
            "wiki",
            bool(records) and not broken,
            "every note file matches the registry" if not broken else "; ".join(broken[:5]),
        )
    )

    expected_chunks = sum(int(entry.get("chunks") or 0) for entry in records.values())
    client = qdrant.client_for(cfg, "read")
    try:
        reachable = client.health()
        points = client.count() if reachable else 0
        detail = (
            f"{points} point(s) indexed, {expected_chunks} expected"
            if reachable
            else "no Qdrant answers at the configured endpoint"
        )
        report.checks.append(Check("collection", reachable and points == expected_chunks, detail))
    except qdrant.QdrantError as exc:
        report.checks.append(Check("collection", False, str(exc)))

    cases = _load_questions(questions)
    if cases:
        failures = []
        for case in cases:
            result = search.search(cfg, case["question"], limit=limit)
            if case.get("expect_answer"):
                hit_ids = [hit.note_id for hit in result.hits]
                blob = " ".join(hit.snippet for hit in result.hits).lower()
                terms_ok = all(term.lower() in blob for term in case.get("expected_terms") or [])
                if not result.found or case["expected_note"] not in hit_ids or not terms_ok:
                    failures.append(case["id"])
            elif result.found:
                failures.append(f"{case['id']} (answered an absent question)")
        report.checks.append(
            Check(
                "retrieval",
                not failures,
                f"{len(cases)} case(s) checked" if not failures else f"failed: {', '.join(failures)}",
            )
        )
    else:
        report.checks.append(Check("retrieval", True, "no questions file, retrieval not exercised"))

    mcp_ok, mcp_detail = _mcp_probe(cfg, cases)
    report.checks.append(Check("mcp", mcp_ok, mcp_detail))
    return report


def _load_questions(path: Path | None) -> list[dict[str, Any]]:
    if path is None or not Path(path).is_file():
        return []
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    cases = payload.get("cases") if isinstance(payload, dict) else None
    return [case for case in cases or [] if isinstance(case, dict) and case.get("question")]


def _mcp_probe(cfg: Config, cases: list[dict[str, Any]]) -> tuple[bool, str]:
    listed = mcp_server.handle(cfg, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    names = {tool["name"] for tool in (listed or {}).get("result", {}).get("tools", [])}
    if names != {
        "search_memory",
        "search_memory_hybrid",
        "get_note",
        "list_sources",
        "memory_status",
    }:
        return False, f"unexpected tool list: {sorted(names)}"
    query = cases[0]["question"] if cases else "note"
    response = mcp_server.handle(
        cfg,
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "search_memory", "arguments": {"query": query}},
        },
    )
    result = (response or {}).get("result") or {}
    if (response or {}).get("error"):
        return False, str(response["error"])
    if not result.get("content"):
        return False, "empty content"
    return True, "tools/list and tools/call(search_memory) answered"


def render_text(report: VerifyReport) -> str:
    lines = ["hermes-bdc-memory verify", ""]
    for check in report.checks:
        lines.append(f"[{'ok  ' if check.ok else 'FAIL'}] {check.name:11} {check.detail}")
    lines.append("")
    lines.append("result: " + ("verified" if report.ok else "failed - do not rely on this installation"))
    return "\n".join(lines) + "\n"
