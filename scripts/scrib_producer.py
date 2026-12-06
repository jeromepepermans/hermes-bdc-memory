#!/usr/bin/env python3
"""Reference Markdown producer for the raw intake.

The intake contract is a directory: a Markdown file appears in ``[paths] raw`` and
the next ``ingest`` picks it up. This script is a *reference producer* for that
contract — the smallest correct implementation of "write a note where ingestion
will find it, without ever exposing a half-written file".

Why it exists: a producer that writes directly into ``raw/`` can be read mid-write,
which produces a truncated note and a confusing registry entry. Writing to a
temporary file in the same directory and renaming it is atomic on POSIX: a reader
sees the old file or the complete new one, never a partial one.

It is deliberately not a Scrib client. Scrib is an external tool on the operator's
machine; this script only defines what "a correct producer" means.

Usage::

    python3 scripts/scrib_producer.py --raw ~/vault/raw --file note.md \
        --id note-042 --title "Titre" --lang fr

    printf '# Note\n' | python3 scripts/scrib_producer.py --raw ~/vault/raw \
        --stdin --id note-043 --title "Note" --lang fr

Exit codes: 0 written, 2 bad input, 3 refused (target exists and --replace absent).
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path


def render(note_id: str, title: str, lang: str, body: str, source: str) -> str:
    frontmatter = [
        "---",
        f"id: {note_id}",
        f"title: {title}",
        f"lang: {lang}",
        f"source: {source}",
        f"created_at: {datetime.now(UTC).replace(microsecond=0).isoformat()}",
        "---",
        "",
    ]
    return "\n".join(frontmatter) + body.rstrip("\n") + "\n"


def write_atomic(target: Path, payload: str) -> None:
    """A rename is atomic: readers never see a partial note."""
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}-", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, target)
    except OSError:
        Path(temp_name).unlink(missing_ok=True)
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write a note into the raw intake, atomically.")
    parser.add_argument("--raw", type=Path, required=True, help="the configured raw directory")
    parser.add_argument("--file", type=Path, default=None, help="Markdown body to import")
    parser.add_argument("--stdin", action="store_true", help="read the body from stdin instead")
    parser.add_argument("--id", required=True, dest="note_id", help="note id (frontmatter id)")
    parser.add_argument("--title", default="", help="hint only: defaults to the id")
    parser.add_argument("--lang", default="und", help="language code")
    parser.add_argument("--source", default="reference-producer", help="producer name recorded in frontmatter")
    parser.add_argument("--replace", action="store_true", help="overwrite an existing note")
    args = parser.parse_args(argv)

    if args.stdin:
        body = sys.stdin.read()
    elif args.file:
        try:
            body = args.file.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            print(f"cannot read {args.file}: {exc}", file=sys.stderr)
            return 2
    else:
        print("either --file or --stdin is required", file=sys.stderr)
        return 2
    if not body.strip():
        print("refusing to write an empty note", file=sys.stderr)
        return 2

    target = args.raw / f"{args.note_id}.md"
    if target.exists() and not args.replace:
        print(f"{target} already exists (use --replace to overwrite)", file=sys.stderr)
        return 3

    write_atomic(target, render(args.note_id, args.title or args.note_id, args.lang, body, args.source))
    print(target)
    return 0


if __name__ == "__main__":
    sys.exit(main())
