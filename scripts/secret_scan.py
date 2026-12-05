#!/usr/bin/env python3
"""Secret scan: working tree, staged changes, or every commit in the history.

Runs on the standard library only, so it works in a fresh CI container with no
network access. Findings are masked: the scan prints enough to locate a leak,
never enough to reuse it.

Usage:
    python3 scripts/secret_scan.py                 # tracked files (git) or a tree walk
    python3 scripts/secret_scan.py --staged        # staged diff only (pre-commit hook)
    python3 scripts/secret_scan.py --history       # every commit, including the initial one
    python3 scripts/secret_scan.py --path fixtures # restrict to a subdirectory

Exit codes: 0 clean, 1 findings, 3 not a git repository (with --history/--staged).
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("github-token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("github-fine-grained", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("aws-access-key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("slack-token", re.compile(r"\bxox[abprs]-[0-9A-Za-z-]{10,}\b")),
    ("openai-style-key", re.compile(r"\bsk-[A-Za-z0-9]{24,}\b")),
    ("private-key-block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----")),
    ("qdrant-api-key", re.compile(r"(?i)qdrant[_-]?api[_-]?key\s*[:=]\s*[\"']?[A-Za-z0-9_-]{24,}")),
    (
        "credential-assignment",
        re.compile(
            r"(?i)\b(?:api[_-]?key|secret|token|passwd|password)\b\s*[:=]\s*[\"']([A-Za-z0-9_\-./+]{20,})[\"']"
        ),
    ),
)

ALLOWED_FRAGMENTS = (
    "<",
    "example",
    "placeholder",
    "changeme",
    "your-",
    "xxxx",
    "redacted",
    "synthetic",
    "not-a-real",
    "$",
    "${",
)

TEXT_SUFFIXES = {
    ".md", ".py", ".toml", ".yml", ".yaml", ".json", ".txt", ".cfg", ".ini",
    ".sh", ".env", ".example", ".gitignore", ".gitattributes", ".editorconfig",
}
MAX_FILE_BYTES = 2_000_000


@dataclass(frozen=True)
class Finding:
    location: str
    rule: str
    masked: str

    def render(self) -> str:
        return f"{self.location}: {self.rule}: {self.masked}"


def mask(value: str) -> str:
    if len(value) <= 8:
        return "*" * len(value)
    return f"{value[:4]}...{value[-2:]} ({len(value)} chars)"


def is_allowed(matched: str) -> bool:
    lowered = matched.lower()
    return any(fragment in lowered for fragment in ALLOWED_FRAGMENTS)


def scan_text(label: str, text: str) -> list[Finding]:
    findings: list[Finding] = []
    for rule, pattern in RULES:
        for match in pattern.finditer(text):
            candidate = match.group(1) if match.groups() else match.group(0)
            if is_allowed(candidate) or is_allowed(match.group(0)):
                continue
            line = text.count("\n", 0, match.start()) + 1
            findings.append(Finding(f"{label}:{line}", rule, mask(candidate)))
    return findings


def looks_textual(data: bytes) -> bool:
    if b"\x00" in data[:4096]:
        return False
    return len(data) <= MAX_FILE_BYTES


def iter_tree(root: Path, subdir: str | None) -> Iterator[tuple[str, bytes]]:
    base = root / subdir if subdir else root
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        if ".git" in path.parts:
            continue
        if path.suffix.lower() not in TEXT_SUFFIXES and path.name not in {".gitignore", ".gitattributes"}:
            continue
        try:
            yield str(path.relative_to(root)), path.read_bytes()
        except OSError:
            continue


def _git(root: Path, *args: str) -> bytes:
    result = subprocess.run(
        ["git", *args], cwd=root, capture_output=True, check=False
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.decode("utf-8", "replace").strip())
    return result.stdout


def is_git_repo(root: Path) -> bool:
    try:
        _git(root, "rev-parse", "--is-inside-work-tree")
    except (RuntimeError, FileNotFoundError):
        return False
    return True


def iter_tracked(root: Path, subdir: str | None) -> Iterator[tuple[str, bytes]]:
    names = _git(root, "ls-files", "-z").split(b"\x00")
    for raw in names:
        if not raw:
            continue
        name = raw.decode("utf-8", "replace")
        path = root / name
        if subdir and not name.startswith(subdir.strip("/") + "/"):
            continue
        if not path.is_file():
            continue
        if path.suffix.lower() not in TEXT_SUFFIXES and path.name not in {".gitignore", ".gitattributes"}:
            continue
        yield name, path.read_bytes()


def iter_history(root: Path, subdir: str | None) -> Iterator[tuple[str, bytes]]:
    commits = _git(root, "rev-list", "--all").decode("utf-8", "replace").split()
    seen: set[tuple[str, int]] = set()
    for commit in commits:
        listing = _git(root, "ls-tree", "-r", "-z", "--full-tree", commit).split(b"\x00")
        for entry in listing:
            if not entry:
                continue
            meta, _, raw_name = entry.partition(b"\t")
            parts = meta.split()
            if len(parts) != 3 or parts[1] != b"blob":
                continue
            name = raw_name.decode("utf-8", "replace")
            if subdir and not name.startswith(subdir.strip("/") + "/"):
                continue
            if Path(name).suffix.lower() not in TEXT_SUFFIXES and Path(name).name not in {
                ".gitignore",
                ".gitattributes",
            }:
                continue
            blob = parts[2].decode()
            key = (blob, 0)
            if key in seen:
                continue
            seen.add(key)
            try:
                data = _git(root, "cat-file", "-p", blob)
            except RuntimeError:
                continue
            if looks_textual(data):
                yield f"{commit[:8]}:{name}", data


def scan_sources(sources: Iterator[tuple[str, bytes]]) -> list[Finding]:
    findings: list[Finding] = []
    for label, data in sources:
        if not looks_textual(data):
            continue
        findings.extend(scan_text(label, data.decode("utf-8", "replace")))
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scan for committed secrets.")
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--path", default=None, help="restrict to a subdirectory")
    parser.add_argument("--history", action="store_true", help="scan every commit in the repository")
    parser.add_argument("--staged", action="store_true", help="scan the staged index")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    root = args.root.resolve()
    if args.history:
        if not is_git_repo(root):
            print(f"secret-scan: {root} is not a git repository", file=sys.stderr)
            return 3
        sources = iter_history(root, args.path)
        scope = "git history (all commits)"
    elif args.staged:
        if not is_git_repo(root):
            print(f"secret-scan: {root} is not a git repository", file=sys.stderr)
            return 3
        names = _git(root, "diff", "--cached", "--name-only", "-z").split(b"\x00")
        entries = []
        for raw in names:
            name = raw.decode("utf-8", "replace")
            path = root / name
            if name and path.is_file():
                entries.append((name, path.read_bytes()))
        sources = iter(entries)
        scope = "staged changes"
    else:
        sources = iter_tracked(root, args.path) if is_git_repo(root) else iter_tree(root, args.path)
        scope = "tracked files" if is_git_repo(root) else "working tree"

    findings = scan_sources(sources)
    if not args.quiet:
        print(f"secret-scan: scope={scope} root={root}")
    for finding in findings:
        print(finding.render())
    if not args.quiet:
        verdict = "clean" if not findings else f"{len(findings)} finding(s)"
        print(f"secret-scan: {verdict}")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
