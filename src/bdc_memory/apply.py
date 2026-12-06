"""``apply``: reconcile the host with the plan, idempotently.

Guarantees, in order of importance:

1. **Nothing is written before every decision is taken.** The whole write set is
   computed first; any refusal aborts the run with zero side effects.
2. **A file this tool did not create is never touched.** Ownership comes from the
   manifest, not from a filename pattern.
3. **A file edited by a human after apply is never overwritten.** The content hash
   recorded in the manifest must still match.
4. **Every update is preceded by a backup** of the current bytes.
5. **A second run with the same configuration is a no-op**: no file is rewritten,
   no manifest timestamp moves.
6. **A service is started only with an explicit, matching approval digest.**
   ``apply`` never stops anything, never pulls an unpinned image, and never
   publishes a port on a public interface.
7. **A failure leaves a re-runnable state**: re-running after the cause is fixed
   converges, because every step is decide-then-write.

Exit codes: 0 applied / no-op, 1 internal error, 2 blocking environment,
3 refused by a safety rule, 4 partial (a hard step failed).
"""

from __future__ import annotations

import contextlib
import dataclasses
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from bdc_memory import __version__, qdrant, state
from bdc_memory import plan as plan_mod
from bdc_memory.config import Config, render_toml

OK = 0
INTERNAL = 1
BLOCKING = 2
REFUSED = 3
PARTIAL = 4

WORK_SUBDIRS = ("config", "state", "state/qdrant", "corpus", "logs", "backup")
SERVICE_TIMEOUT = 180


@dataclass
class Deferred:
    component: str
    reason: str
    action: str = ""

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclass
class Outcome:
    status: str = "applied"
    exit_code: int = OK
    digest: str = ""
    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    adopted: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    refusals: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    deferred: list[Deferred] = field(default_factory=list)
    backup: str | None = None
    collection: dict[str, Any] | None = None
    services: dict[str, Any] | None = None

    @property
    def changed(self) -> bool:
        return bool(self.created or self.updated)

    def as_dict(self) -> dict[str, Any]:
        return {
            "tool": "hermes-bdc-memory",
            "command": "apply",
            "version": __version__,
            "status": self.status,
            "exit_code": self.exit_code,
            "digest": self.digest,
            "created": self.created,
            "updated": self.updated,
            "adopted": self.adopted,
            "skipped": self.skipped,
            "refusals": self.refusals,
            "errors": self.errors,
            "deferred": [item.as_dict() for item in self.deferred],
            "backup": self.backup,
            "collection": self.collection,
            "services": self.services,
        }


def default_runner(command: list[str]) -> tuple[int, str]:
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, timeout=SERVICE_TIMEOUT, check=False
        )
    except FileNotFoundError:
        return 127, "docker not found"
    except subprocess.TimeoutExpired:
        return 124, f"timed out after {SERVICE_TIMEOUT}s"
    output = (completed.stdout or "").strip() or (completed.stderr or "").strip()
    return completed.returncode, output.splitlines()[-1] if output else ""


def _targets(cfg: Config) -> list[Path]:
    work = cfg.resolved(cfg.paths.work_dir)
    return [
        cfg.config_target,
        work / "docker-compose.yml",
    ]


def _desired(planned: plan_mod.Plan, cfg: Config) -> dict[Path, str]:
    """Desired file contents, keyed by absolute path."""
    work = cfg.resolved(cfg.paths.work_dir)
    desired: dict[Path, str] = {cfg.config_target: render_toml(cfg)}
    stack = next(component for component in planned.components if component.id == "qdrant_stack")
    if stack.state != plan_mod.EXTERNAL:
        desired[work / "docker-compose.yml"] = plan_mod.compose_payload(cfg)
    return desired


def run(
    cfg: Config,
    *,
    approve: str | None = None,
    start_services: bool = False,
    runner: Callable[[list[str]], tuple[int, str]] | None = None,
    prune_backups: int = 10,
) -> Outcome:
    planned = plan_mod.build(cfg)
    outcome = Outcome(digest=planned.digest)
    work = cfg.resolved(cfg.paths.work_dir)

    # ---- preflight: every refusal is decided before anything is written ----
    if approve is not None and approve.strip() != planned.digest:
        outcome.refusals.append(
            "the approval digest does not match the current plan: the host state or the "
            f"configuration changed since it was approved (plan is {planned.digest})"
        )
    if start_services and approve != planned.digest:
        outcome.refusals.append("starting services requires --approve with the current plan digest")

    conflicts = [component for component in planned.components if component.state == plan_mod.CONFLICT]
    if conflicts:
        outcome.refusals.extend(f"{component.id}: {component.blocked_reason}" for component in conflicts)

    try:
        manifest = state.load(work)
    except state.StateError as exc:
        outcome.refusals.append(str(exc))
        manifest = None

    desired = _desired(planned, cfg)
    decisions: dict[Path, tuple[str, str]] = {}
    for path, text in desired.items():
        action, reason = state.decide(path, text, manifest)
        decisions[path] = (action, reason)
        if action == state.REFUSE:
            outcome.refusals.append(reason)
        elif action == state.CREATE:
            outcome.created.append(str(path))
        elif action == state.UPDATE:
            outcome.updated.append(str(path))
        elif action == state.ADOPT:
            outcome.adopted.append(str(path))
            outcome.skipped.append(str(path))
        else:
            outcome.skipped.append(str(path))

    missing_dirs = [work / name for name in WORK_SUBDIRS if not (work / name).is_dir()]
    spec = qdrant.spec_from_config(cfg)
    collection_plan = _preflight_collection(cfg, spec, outcome)

    if outcome.refusals:
        outcome.status = "refused"
        outcome.exit_code = REFUSED
        return outcome

    # ---- no-op fast path: nothing to write, nothing to create ----
    if (
        not outcome.created
        and not outcome.updated
        and not outcome.adopted
        and not missing_dirs
        and collection_plan is None
        and manifest is not None
    ):
        outcome.status = "no-op"
        outcome.exit_code = OK
        return outcome

    # ---- backup before the first change ----
    existing_to_change = [path for path in desired if decisions[path][0] == state.UPDATE]
    try:
        backup = state.create_backup(work, existing_to_change, reason=f"apply {__version__}")
    except state.StateError as exc:
        outcome.refusals.append(str(exc))
        outcome.status = "refused"
        outcome.exit_code = REFUSED
        return outcome
    if backup is not None:
        outcome.backup = str(backup.directory)

    # ---- write ----
    manifest = manifest or state.new_manifest(config_digest=planned.digest)
    try:
        for directory in missing_dirs:
            directory.mkdir(parents=True, exist_ok=True)
            directory.chmod(0o750)
        for path, text in desired.items():
            action = decisions[path][0]
            if action in (state.CREATE, state.UPDATE):
                state.write_text(path, text)
            state.record_write(manifest, path, text)
    except (OSError, state.StateError) as exc:
        outcome.errors.append(str(exc))
        outcome.status = "partial"
        outcome.exit_code = PARTIAL
        return outcome

    # ---- collection ----
    if collection_plan is not None:
        _apply_collection(cfg, spec, outcome, manifest)

    # ---- services (explicit approval only) ----
    if start_services:
        outcome.services = _start_services(work, runner or default_runner, outcome)

    manifest["tool_version"] = __version__
    manifest["config_digest"] = planned.digest
    manifest["applied_at"] = state.utc_now()
    manifest["runs"] = (manifest.get("runs") or [])[-state.MAX_RUNS + 1 :] + [
        {
            "at": state.utc_now(),
            "version": __version__,
            "digest": planned.digest,
            "created": len(outcome.created),
            "updated": len(outcome.updated),
            "status": outcome.status,
        }
    ]
    try:
        state.save(work, manifest)
    except state.StateError as exc:
        outcome.errors.append(str(exc))

    if outcome.errors:
        outcome.status = "partial"
        outcome.exit_code = PARTIAL
    with contextlib.suppress(OSError):
        state.prune_backups(work, keep=prune_backups)
    return outcome


def _preflight_collection(cfg: Config, spec: qdrant.CollectionSpec, outcome: Outcome) -> Any:
    """Decide the collection step before writing. Returns a status or ``None``."""
    if spec.vector_size <= 0:
        outcome.deferred.append(
            Deferred(
                "collection",
                "[index] vector_size is 0: the embedding model is not pinned, so the "
                "collection dimension is unknown (milestone 3)",
            )
        )
        return None
    client = qdrant.client_for(cfg, "write")
    if not qdrant.key_present(cfg, "write"):
        outcome.deferred.append(
            Deferred("collection", f"write credential {cfg.qdrant.write_key_env} is not set")
        )
        return None
    try:
        if not client.health():
            outcome.deferred.append(
                Deferred(
                    "collection",
                    f"no Qdrant answers at {client.url}: start it, then re-run apply",
                )
            )
            return None
        existing = client.get_collection(spec.name)
    except qdrant.QdrantError as exc:
        outcome.errors.append(str(exc))
        return None
    if existing is not None:
        check = client.ensure_collection(spec)
        if check.status == "mismatch":
            outcome.refusals.append(check.detail)
            return None
        outcome.deferred.append(Deferred("collection", check.detail, "present"))
        return None
    return "create"


def _apply_collection(
    cfg: Config, spec: qdrant.CollectionSpec, outcome: Outcome, manifest: dict[str, Any]
) -> None:
    client = qdrant.client_for(cfg, "write")
    try:
        result = client.ensure_collection(spec)
    except qdrant.QdrantError as exc:
        outcome.errors.append(f"collection {spec.name}: {exc}")
        return
    if result.status == "mismatch":
        outcome.refusals.append(result.detail)
        return
    manifest["collection"] = {
        "name": spec.name,
        "vector_size": spec.vector_size,
        "distance": spec.distance,
        "status": result.status,
        "at": state.utc_now(),
    }
    outcome.collection = manifest["collection"]
    outcome.skipped.append(f"collection {spec.name} ({result.status})")


def _start_services(
    work: Path, runner: Callable[[list[str]], tuple[int, str]], outcome: Outcome
) -> dict[str, Any]:
    compose = work / "docker-compose.yml"
    if not compose.is_file():
        outcome.errors.append("no compose file to start: an external Qdrant is in use")
        return {"started": False, "reason": "no compose file"}
    code, output = runner(["docker", "compose", "-f", str(compose), "up", "-d"])
    if code != 0:
        outcome.errors.append(f"docker compose up failed ({code}): {output}")
        return {"started": False, "command": "docker compose up -d", "code": code}
    return {"started": True, "command": "docker compose up -d"}


def render_text(outcome: Outcome) -> str:
    lines = [f"hermes-bdc-memory apply {__version__}"]
    lines.append("")
    for path in outcome.created:
        lines.append(f"[create] {path}")
    for path in outcome.updated:
        lines.append(f"[update] {path}")
    for path in outcome.adopted:
        lines.append(f"[adopt ] {path}")
    for path in outcome.skipped:
        lines.append(f"[skip  ] {path}")
    if outcome.backup:
        lines.append(f"[backup] {outcome.backup}")
    for refusal in outcome.refusals:
        lines.append(f"[refuse] {refusal}")
    for error in outcome.errors:
        lines.append(f"[error ] {error}")
    for item in outcome.deferred:
        lines.append(f"[defer ] {item.component}: {item.reason}")
    if outcome.services:
        state_label = "started" if outcome.services.get("started") else "not started"
        lines.append(f"[svc   ] {state_label}: {outcome.services.get('command', '')}")
    lines.append("")
    if outcome.status == "no-op":
        lines.append("result: no-op - the host is already in the desired state")
    elif outcome.status == "refused":
        lines.append("result: refused - nothing was written")
    elif outcome.status == "partial":
        lines.append("result: partial - fix the errors above and re-run apply (it converges)")
    else:
        lines.append("result: applied")
    if outcome.deferred:
        lines.append(f"{len(outcome.deferred)} step(s) deferred, listed above")
    lines.append(f"plan digest: {outcome.digest}")
    return "\n".join(lines) + "\n"
