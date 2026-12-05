"""Command line interface: ``doctor`` and ``plan``.

Exit codes (stable, documented in README):
    0  success / usable host / no-op plan
    1  unexpected internal error
    2  blocking problem (doctor failure, strict warning, or unreadable config)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from bdc_memory import __version__, doctor, plan
from bdc_memory.config import ConfigError, load


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hermes-bdc-memory",
        description="Read-only doctor and dry-run plan for a self-hosted Hermes memory stack.",
    )
    parser.add_argument("--version", action="version", version=f"hermes-bdc-memory {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    doctor_parser = subparsers.add_parser(
        "doctor", help="detect the host environment (read-only)"
    )
    doctor_parser.add_argument("--config", type=Path, default=None, help="TOML configuration file")
    doctor_parser.add_argument("--json", action="store_true", dest="as_json", help="machine-readable output")
    doctor_parser.add_argument(
        "--strict", action="store_true", help="treat warnings as failures (exit 2)"
    )

    plan_parser = subparsers.add_parser(
        "plan", help="show what apply would change (dry run, no writes)"
    )
    plan_parser.add_argument("--config", type=Path, default=None, help="TOML configuration file")
    plan_parser.add_argument("--json", action="store_true", dest="as_json", help="machine-readable output")
    plan_parser.add_argument(
        "--no-diff", action="store_false", dest="show_diff", help="omit unified diffs"
    )
    plan_parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="also write the plan to this file (the only write this command performs)",
    )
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

    planned = plan.build(cfg)
    rendered = plan.render_json(planned) if args.as_json else plan.render_text(planned, args.show_diff)
    print(rendered, end="")
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
        print(f"\nplan written to {args.output}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
