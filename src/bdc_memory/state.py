"""Persistent state for ``apply``: manifest, ownership, drift, backups.

The manifest is the memory of the installer. It records every file this tool
created, with its content hash, so that a second run can be a true no-op and so
that a file edited by a human is never silently overwritten.

Rules enforced here:

* a file that exists and is not in the manifest is *foreign*: refuse to touch it;
* a file in the manifest whose hash changed *outside* apply is *drifted*: refuse;
* a file we wrote and nobody touched may be updated to a new desired state;
* every write is preceded by a backup of the current bytes.

All writes are atomic (temporary file in the same directory + ``os.replace``).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bdc_memory import __version__

MANIFEST_NAME = "manifest.json"
SCHEMA = 1
TOOL = "hermes-bdc-memory"
MAX_RUNS = 20 # keep the manifest small: it is rewritten on every apply

CREATE = "create"
UPDATE = "update"
SKIP = "skip"
ADOPT = "adopt"
REFUSE = "refuse"


class StateError(RuntimeError):
    """Raised when the persisted state cannot be read or written safely."""


def utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def manifest_path(work_dir: Path) -> Path:
    return work_dir / MANIFEST_NAME


def new_manifest(*, config_digest: str = "") -> dict[str, Any]:
    return {
        "schema": SCHEMA,
        "tool": TOOL,
        "tool_version": __version__,
        "config_digest": config_digest,
        "applied_at": utc_now(),
        "files": {},
        "collection": None,
        "runs": [],
    }


def load(work_dir: Path) -> dict[str, Any] | None:
    """Load the manifest, or ``None`` when apply has never run here."""
    path = manifest_path(work_dir)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        raise StateError(f"manifest is unreadable: {path}: {exc}") from exc
    if not isinstance(data, dict) or data.get("tool") != TOOL:
        raise StateError(f"manifest is not ours: {path}")
    if data.get("schema") != SCHEMA:
        raise StateError(f"manifest schema {data.get('schema')} is not supported (expected {SCHEMA})")
    data.setdefault("files", {})
    data.setdefault("runs", [])
    return data


def save(work_dir: Path, data: dict[str, Any]) -> Path:
    """Atomic manifest write: a crash never leaves a half-written manifest."""
    work_dir.mkdir(parents=True, exist_ok=True)
    target = manifest_path(work_dir)
    payload = json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    descriptor, temp_name = tempfile.mkstemp(dir=work_dir, prefix=".manifest-", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, target)
    except OSError as exc:
        Path(temp_name).unlink(missing_ok=True)
        raise StateError(f"cannot write manifest {target}: {exc}") from exc
    return target


def record(manifest: dict[str, Any], path: str) -> dict[str, Any] | None:
    return manifest.get("files", {}).get(path)


def decide(path: Path, desired_text: str, manifest: dict[str, Any] | None) -> tuple[str, str]:
    """Decide what to do with one target file. Never writes."""
    if not path.exists():
        return CREATE, ""
    if not path.is_file():
        return REFUSE, f"{path} exists and is not a regular file"
    try:
        current = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return REFUSE, f"{path} is not readable as UTF-8 text: {exc}"

    entry = record(manifest or {}, str(path))
    if entry is None:
        if current == desired_text:
            # Crash recovery: apply wrote the file but died before saving the manifest.
            # Recording ownership without writing anything is safe, and refusing here
            # would leave the host permanently unmanageable.
            return ADOPT, "identical to the desired content; adopted without writing"
        return REFUSE, f"{path} exists and was not created by {TOOL}"
    current_hash = sha256_text(current)
    if current_hash != entry.get("sha256"):
        return REFUSE, f"{path} was modified outside apply since the last run"
    if current == desired_text:
        return SKIP, "already in the desired state"
    return UPDATE, "managed by apply; updating to the new desired state"


def record_write(manifest: dict[str, Any], path: Path, text: str) -> None:
    """Record a file this tool just wrote (or is about to write)."""
    entry = manifest["files"].get(str(path))
    now = utc_now()
    manifest["files"][str(path)] = {
        "sha256": sha256_text(text),
        "size": len(text.encode("utf-8")),
        "created_at": entry["created_at"] if entry else now,
        "updated_at": now,
    }


def write_text(path: Path, text: str) -> None:
    """Atomic UTF-8 write with the permissions a config file deserves."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}-", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        Path(temp_name).chmod(0o640)
        os.replace(temp_name, path)
    except OSError as exc:
        Path(temp_name).unlink(missing_ok=True)
        raise StateError(f"cannot write {path}: {exc}") from exc


@dataclass
class Backup:
    """Result of a backup run."""

    directory: Path
    files: dict[str, str] = field(default_factory=dict)
    reason: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"directory": str(self.directory), "files": dict(self.files), "reason": self.reason}


def _copy_name(original: Path, index: int) -> str:
    """Stable, path-traversal-free file name for a copy."""
    flat = original.as_posix().lstrip("/").replace("/", "__")
    return f"{index:03d}__{flat}"


def create_backup(work_dir: Path, targets: list[Path], *, reason: str) -> Backup | None:
    """Copy existing targets before a write. Returns ``None`` if nothing to copy."""
    existing = [path for path in targets if path.is_file()]
    if not existing:
        return None
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    directory = work_dir / "backup" / stamp
    suffix = 1
    while directory.exists():
        suffix += 1
        directory = work_dir / "backup" / f"{stamp}-{suffix}"
    (directory / "files").mkdir(parents=True, exist_ok=True)

    backup = Backup(directory=directory, reason=reason)
    records = []
    for index, source in enumerate(existing):
        copy = directory / "files" / _copy_name(source, index)
        try:
            shutil.copy2(source, copy)
        except OSError as exc:
            raise StateError(f"backup of {source} failed, nothing was written: {exc}") from exc
        backup.files[str(source)] = str(copy)
        records.append({"source": str(source), "copy": str(copy), "sha256": sha256_file(source)})

    (directory / "pre-state.json").write_text(
        json.dumps(
            {
                "tool": TOOL,
                "tool_version": __version__,
                "created_at": utc_now(),
                "reason": reason,
                "files": records,
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    return backup


@dataclass
class RestoreReport:
    directory: str
    restored: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    refused: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.refused and not self.missing

    def as_dict(self) -> dict[str, Any]:
        return {
            "directory": self.directory,
            "restored": self.restored,
            "skipped": self.skipped,
            "refused": self.refused,
            "missing": self.missing,
            "ok": self.ok,
        }


def list_backups(work_dir: Path) -> list[Path]:
    root = work_dir / "backup"
    if not root.is_dir():
        return []
    return sorted((path for path in root.iterdir() if path.is_dir()), reverse=True)


def write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}-", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    except OSError as exc:
        Path(temp_name).unlink(missing_ok=True)
        raise StateError(f"cannot write {path}: {exc}") from exc


def restore_backup(backup_dir: Path, work_dir: Path, manifest: dict[str, Any] | None) -> RestoreReport:
    """Put back the bytes recorded in a backup, refusing anything ambiguous.

    Never deletes: a file that exists and was changed since apply is refused, not
    overwritten. Files absent from the backup are left alone.
    """
    report = RestoreReport(directory=str(backup_dir))
    pre_state = backup_dir / "pre-state.json"
    if not pre_state.is_file():
        report.missing.append(str(pre_state))
        return report
    try:
        payload = json.loads(pre_state.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        report.missing.append(f"{pre_state}: {exc}")
        return report

    for entry in payload.get("files", []):
        source = Path(entry["source"])
        copy = Path(entry["copy"])
        if not copy.is_file():
            # A backup moved to another disk keeps its files under ./files: resolve by
            # name instead of trusting the absolute path recorded on the source host.
            moved = backup_dir / "files" / copy.name
            if moved.is_file():
                copy = moved
            else:
                report.missing.append(str(copy))
                continue
        recorded = (manifest or {}).get("files", {}).get(str(source), {}).get("sha256")
        if source.exists():
            current = sha256_file(source)
            if recorded and current != recorded:
                report.refused.append(f"{source}: changed since apply, not overwritten")
                continue
            if not recorded and current != entry.get("sha256"):
                report.refused.append(
                    f"{source}: no manifest entry, cannot prove the current file is ours"
                )
                continue
            if current == entry.get("sha256"):
                report.skipped.append(str(source))
                continue
        write_bytes(source, copy.read_bytes())
        report.restored.append(str(source))
        if manifest is not None:
            text = source.read_text(encoding="utf-8", errors="replace")
            manifest["files"][str(source)] = {
                "sha256": sha256_text(text),
                "size": len(text.encode("utf-8")),
                "created_at": (manifest["files"].get(str(source)) or {}).get("created_at", utc_now()),
                "updated_at": utc_now(),
            }
    if manifest is not None:
        save(work_dir, manifest)
    return report


def prune_backups(work_dir: Path, keep: int = 10) -> list[str]:
    """Keep the most recent backups; returns the directories removed."""
    root = work_dir / "backup"
    if not root.is_dir():
        return []
    entries = sorted((path for path in root.iterdir() if path.is_dir()), reverse=True)
    removed = []
    for path in entries[keep:]:
        shutil.rmtree(path, ignore_errors=True)
        removed.append(str(path))
    return removed
