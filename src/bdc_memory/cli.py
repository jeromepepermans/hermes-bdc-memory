"""Command line interface: doctor, plan, apply, ingest, search, mcp, verify, restore.

Exit codes (stable, documented in README):
    0  success / usable host / no-op plan / applied / verified
    1  unexpected internal error
    2  blocking problem (doctor failure, strict warning, unreadable config,
       failed verification)
    3  refused by a safety rule (stale digest, foreign file, drifted file)
    4  partial: a hard step failed, re-running apply converges
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from bdc_memory import (
    __version__,
    doctor,
    mcp_server,
    plan,
    state,
)
from bdc_memory import (
    apply as apply_mod,
)
from bdc_memory import (
    ingest as ingest_mod,
)
from bdc_memory import (
    search as search_mod,
)
from bdc_memory import (
    verify as verify_mod,
)
from bdc_memory.config import ConfigError, load


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hermes-bdc-memory",
        description="Self-hosted persistent memory for Hermes Agent: install, ingest, search.",
    )
    parser.add_argument("--version", action="version", version=f"hermes-bdc-memory {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    doctor_parser = subparsers.add_parser("doctor", help="detect the host environment (read-only)")
    doctor_parser.add_argument("--config", type=Path, default=None, help="TOML configuration file")
    doctor_parser.add_argument("--json", action="store_true", dest="as_json", help="machine-readable output")
    doctor_parser.add_argument("--strict", action="store_true", help="treat warnings as failures (exit 2)")

    plan_parser = subparsers.add_parser("plan", help="show what apply would change (dry run, no writes)")
    plan_parser.add_argument("--config", type=Path, default=None, help="TOML configuration file")
    plan_parser.add_argument("--json", action="store_true", dest="as_json", help="machine-readable output")
    plan_parser.add_argument("--no-diff", action="store_false", dest="show_diff", help="omit unified diffs")
    plan_parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="also write the plan to this file (the only write this command performs)",
    )

    apply_parser = subparsers.add_parser(
        "apply", help="create only what is missing or approved (idempotent, backed up)"
    )
    apply_parser.add_argument("--config", type=Path, default=None, help="TOML configuration file")
    apply_parser.add_argument("--json", action="store_true", dest="as_json", help="machine-readable output")
    apply_parser.add_argument(
        "--approve",
        default=None,
        metavar="DIGEST",
        help="approval digest printed by plan; required to start a service",
    )
    apply_parser.add_argument(
        "--start-services",
        action="store_true",
        help="run docker compose up -d for the generated stack (requires --approve)",
    )
    apply_parser.add_argument(
        "--keep-backups",
        type=int,
        default=10,
        metavar="N",
        help="number of backup directories to keep (default 10)",
    )

    ingest_parser = subparsers.add_parser("ingest", help="index raw notes into the wiki and Qdrant")
    ingest_parser.add_argument("--config", type=Path, default=None, help="TOML configuration file")
    ingest_parser.add_argument("--json", action="store_true", dest="as_json", help="machine-readable output")
    ingest_parser.add_argument("--dry-run", action="store_true", help="report what would change, write nothing")
    ingest_parser.add_argument("--no-prune", action="store_true", help="keep points of notes removed from raw")
    ingest_parser.add_argument(
        "--hybrid",
        action="store_true",
        help="also sync the separate E5 index, after the historical pass succeeds",
    )

    search_parser = subparsers.add_parser("search", help="hybrid search with sources")
    search_parser.add_argument("query", help="question or keywords")
    search_parser.add_argument("--config", type=Path, default=None, help="TOML configuration file")
    search_parser.add_argument("--json", action="store_true", dest="as_json", help="machine-readable output")
    search_parser.add_argument("--limit", type=int, default=5, help="maximum hits (default 5)")
    search_parser.add_argument("--budget-tokens", type=int, default=None, help="context budget")
    search_parser.add_argument(
        "--exact", action="store_true", help="lexical search only (no vector call)"
    )
    search_parser.add_argument(
        "--hybrid",
        action="store_true",
        help="E5 dense + BM25 + exact fused per chunk (needs the separate E5 index)",
    )

    mcp_parser = subparsers.add_parser("mcp", help="run the read-only MCP server on stdio")
    mcp_parser.add_argument("--config", type=Path, default=None, help="TOML configuration file")

    verify_parser = subparsers.add_parser("verify", help="prove ingestion and retrieval work")
    verify_parser.add_argument("--config", type=Path, default=None, help="TOML configuration file")
    verify_parser.add_argument("--json", action="store_true", dest="as_json", help="machine-readable output")
    verify_parser.add_argument(
        "--questions", type=Path, default=None, help="questions JSON (default: fixtures/synthetic)"
    )
    verify_parser.add_argument("--limit", type=int, default=5, help="hits per retrieval case")

    restore_parser = subparsers.add_parser("restore", help="restore files from a backup")
    restore_parser.add_argument("backup", nargs="?", default=None, help="backup directory, or 'latest'")
    restore_parser.add_argument("--config", type=Path, default=None, help="TOML configuration file")
    restore_parser.add_argument("--json", action="store_true", dest="as_json", help="machine-readable output")

    rollback_parser = subparsers.add_parser("rollback", help="restore the most recent backup")
    rollback_parser.add_argument("--config", type=Path, default=None, help="TOML configuration file")
    rollback_parser.add_argument("--json", action="store_true", dest="as_json", help="machine-readable output")

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        cfg = load(args.config)
    except ConfigError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return 2

    if args.command == "doctor":
        checks = doctor.run(cfg)
        if args.as_json:
            payload = {
                "tool": "hermes-bdc-memory",
                "command": "doctor",
                "version": __version__,
                "strict": args.strict,
                "summary": doctor.summarise(checks),
                "checks": [check.as_dict() for check in checks],
            }
            print(json.dumps(payload, indent=2, ensure_ascii=False))
        else:
            print(doctor.render_text(checks, strict=args.strict))
        return doctor.exit_code(checks, strict=args.strict)

    if args.command == "apply":
        outcome = apply_mod.run(
            cfg,
            approve=args.approve,
            start_services=args.start_services,
            prune_backups=args.keep_backups,
        )
        if args.as_json:
            print(json.dumps(outcome.as_dict(), indent=2, ensure_ascii=False))
        else:
            print(apply_mod.render_text(outcome), end="")
        return outcome.exit_code

    if args.command == "ingest":
        try:
            report = ingest_mod.run(
                cfg, dry_run=args.dry_run, prune=not args.no_prune, hybrid=args.hybrid
            )
        except ingest_mod.IngestError as exc:
            print(f"ingest refused: {exc}", file=sys.stderr)
            return 2
        if args.as_json:
            print(json.dumps(report.as_dict(), indent=2, ensure_ascii=False))
        else:
            print(ingest_mod.render_text(report), end="")
        return 2 if report.errors else 0

    if args.command == "search":
        if args.hybrid:
            from bdc_memory import retrieval

            result = retrieval.hybrid_search(cfg, args.query, limit=args.limit, budget_tokens=args.budget_tokens)
            if args.as_json:
                print(json.dumps(result.as_dict(), indent=2, ensure_ascii=False))
            else:
                print(search_mod.render_text(result), end="")
            return 0
        result = search_mod.search(
            cfg,
            args.query,
            limit=args.limit,
            budget_tokens=args.budget_tokens,
            mode=search_mod.EXACT if args.exact else search_mod.HYBRID,
        )
        if args.as_json:
            print(json.dumps(result.as_dict(), indent=2, ensure_ascii=False))
        else:
            print(search_mod.render_text(result), end="")
        return 0

    if args.command == "mcp":
        return mcp_server.serve(cfg)

    if args.command == "verify":
        questions = args.questions
        if questions is None:
            default = Path(__file__).resolve().parents[2] / "fixtures" / "synthetic" / "questions.json"
            questions = default if default.is_file() else None
        report = verify_mod.run(cfg, questions=questions, limit=args.limit)
        if args.as_json:
            print(json.dumps(report.as_dict(), indent=2, ensure_ascii=False))
        else:
            print(verify_mod.render_text(report), end="")
        return 0 if report.ok else 2

    if args.command == "plan":
        planned = plan.build(cfg)
        rendered = plan.render_json(planned) if args.as_json else plan.render_text(planned, args.show_diff)
        print(rendered, end="")
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(rendered, encoding="utf-8")
            print(f"\nplan written to {args.output}", file=sys.stderr)
        return 0

    # restore / rollback
    work = cfg.resolved(cfg.paths.work_dir)
    if args.command == "rollback" or not args.backup or args.backup == "latest":
        backups = state.list_backups(work)
        if not backups:
            print("no backup to restore", file=sys.stderr)
            return 2
        target = backups[0]
    else:
        target = Path(args.backup).expanduser().resolve()
    try:
        manifest = state.load(work)
        report = state.restore_backup(target, work, manifest)
    except state.StateError as exc:
        print(f"restore failed: {exc}", file=sys.stderr)
        return 2
    if args.as_json:
        print(json.dumps(report.as_dict(), indent=2, ensure_ascii=False))
    else:
        lines = [f"restore {report.directory}"]
        for path in report.restored:
            lines.append(f"[restore] {path}")
        for path in report.skipped:
            lines.append(f"[skip   ] {path}")
        for path in report.refused:
            lines.append(f"[refuse ] {path}")
        for path in report.missing:
            lines.append(f"[missing] {path}")
        lines.append("")
        lines.append("result: " + ("restored" if report.ok else "partial - see lines above"))
        print("\n".join(lines))
    return 0 if report.ok else 2


if __name__ == "__main__":
    sys.exit(main())
