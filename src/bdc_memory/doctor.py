"""``doctor``: read-only environment detection.

``doctor`` answers one question: *what would this installation find if it tried
to install itself here?* It never writes a file, never starts or stops a
service, never pulls an image, and never reads note bodies. Its output is safe
to paste into an issue after a human review (paths only, no content).

Statuses:
    ok    -- requirement satisfied
    warn  -- works, but something should be decided or fixed later
    fail  -- blocks installation on this host
    skip  -- not applicable here (e.g. docker absent because Qdrant is external)
"""

from __future__ import annotations

import dataclasses
import os
import sys
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from bdc_memory import probes
from bdc_memory.config import Config

OK = "ok"
WARN = "warn"
FAIL = "fail"
SKIP = "skip"

STATUS_ORDER = {FAIL: 0, WARN: 1, OK: 2, SKIP: 3}

TARGET_OS_ID = "ubuntu"
TARGET_ARCHES = {"x86_64", "amd64"}
GIB = 1024**3


@dataclass
class Check:
    """Outcome of one detection."""

    id: str
    title: str
    status: str
    detail: str = ""
    hint: str = ""
    data: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


def check_os(cfg: Config) -> Check:
    info = probes.os_release()
    data = dict(info)
    supported = info["id"] == TARGET_OS_ID and info["machine"] in TARGET_ARCHES
    if supported:
        return Check("os", "Operating system", OK, f"{info['pretty']} ({info['machine']})", data=data)
    return Check(
        "os",
        "Operating system",
        WARN,
        f"{info['pretty']} ({info['machine']}) is not a tested target",
        hint="V1 is tested on Ubuntu x86_64 only; other systems are explicitly untested.",
        data=data,
    )


def check_python(cfg: Config) -> Check:
    version = ".".join(str(part) for part in sys.version_info[:3])
    minimum = tuple(int(part) for part in cfg.versions.python_min.split(".")[:2])
    if sys.version_info[:2] >= minimum:
        return Check("python", "Python", OK, f"{version} ({sys.executable})", data={"version": version})
    return Check(
        "python",
        "Python",
        FAIL,
        f"{version} is older than the configured minimum {cfg.versions.python_min}",
        hint="Python 3.11 or newer is required (tomllib, PEP 604 unions).",
        data={"version": version},
    )


def check_git(cfg: Config) -> Check:
    path = probes.which("git")
    if not path:
        return Check("git", "git", WARN, "not found", hint="git is needed to version the vault.")
    code, version = probes.command_output(["git", "--version"], cfg.checks.timeout_seconds)
    if code != 0:
        return Check("git", "git", WARN, version, data={"path": path})
    return Check("git", "git", OK, f"{version} ({path})", data={"path": path})


def check_docker_cli(cfg: Config) -> Check:
    path = probes.which("docker")
    if not path:
        return Check(
            "docker_cli",
            "Docker CLI",
            SKIP,
            "not installed",
            hint="Only needed if this installation runs its own Qdrant container. "
            "An external Qdrant on loopback is supported.",
            data={"path": ""},
        )
    code, version = probes.command_output(["docker", "--version"], cfg.checks.timeout_seconds)
    return Check("docker_cli", "Docker CLI", OK if code == 0 else WARN, version, data={"path": path})


def check_docker_daemon(cfg: Config) -> Check:
    if not probes.which("docker"):
        return Check("docker_daemon", "Docker daemon", SKIP, "docker CLI absent")
    code, version = probes.command_output(
        ["docker", "info", "--format", "{{.ServerVersion}}"], cfg.checks.timeout_seconds
    )
    if code != 0:
        return Check(
            "docker_daemon",
            "Docker daemon",
            WARN,
            f"unreachable: {version}",
            hint="The daemon is only required for the bundled Qdrant stack.",
        )
    return Check("docker_daemon", "Docker daemon", OK, f"server {version}", data={"server": version})


def check_compose(cfg: Config) -> Check:
    if not probes.which("docker"):
        return Check("compose", "Docker Compose", SKIP, "docker CLI absent")
    code, version = probes.command_output(
        ["docker", "compose", "version", "--short"], cfg.checks.timeout_seconds
    )
    if code != 0:
        return Check(
            "compose",
            "Docker Compose",
            WARN,
            f"v2 plugin not usable: {version}",
            hint="Docker Compose v2 (the docker compose plugin) is required.",
        )
    return Check("compose", "Docker Compose", OK, f"v{version.lstrip('v')}", data={"version": version})


def check_qdrant(cfg: Config) -> Check:
    parts = urllib.parse.urlsplit(cfg.qdrant.url)
    host = parts.hostname or ""
    if not host:
        return Check("qdrant", "Qdrant endpoint", FAIL, "no host in [qdrant] url", data={"url": ""})
    loopback = probes.is_loopback(host)
    health = probes.http_get(
        probes.redact_url(cfg.qdrant.url).rstrip("/") + "/healthz",
        cfg.checks.http_timeout_seconds,
    )
    data = {
        "url": health["url"],
        "loopback": loopback,
        "reachable": health["ok"],
        "status": health["status"],
    }
    if not health["ok"]:
        return Check(
            "qdrant",
            "Qdrant endpoint",
            WARN,
            f"{health['url']} unreachable ({health.get('error', 'error')})",
            hint="Expected before install: apply (milestone 2) creates the container. "
            "An existing Qdrant is also fine.",
            data=data,
        )
    if not loopback:
        return Check(
            "qdrant",
            "Qdrant endpoint",
            WARN,
            f"{health['url']} reachable over a non-loopback host",
            hint="Loopback is the default: expose Qdrant only behind a reverse proxy with "
            "authentication if you must.",
            data=data,
        )
    return Check("qdrant", "Qdrant endpoint", OK, f"{health['url']} healthy (loopback)", data=data)


def check_credentials(cfg: Config) -> Check:
    data = {
        "readonly_key_env": cfg.qdrant.readonly_key_env,
        "write_key_env": cfg.qdrant.write_key_env,
        "write_key_present_here": bool(os.environ.get(cfg.qdrant.write_key_env)),
        "readonly_key_present_here": bool(os.environ.get(cfg.qdrant.readonly_key_env)),
    }
    if cfg.qdrant.readonly_key_env == cfg.qdrant.write_key_env:
        return Check(
            "credentials",
            "Credential separation",
            FAIL,
            "read and write credentials point at the same variable",
            hint="The MCP read path must never be able to write.",
            data=data,
        )
    if data["write_key_present_here"]:
        return Check(
            "credentials",
            "Credential separation",
            WARN,
            "a write credential is exported in this shell",
            hint="Run doctor (and serve MCP) in a context that only carries the read-only key.",
            data=data,
        )
    return Check(
        "credentials",
        "Credential separation",
        OK,
        "distinct variable names; no write credential in this shell",
        data=data,
    )


def check_hermes_home(cfg: Config) -> Check:
    home = cfg.resolved(cfg.paths.hermes_home)
    info = probes.path_info(home)
    profiles = probes.list_names(home / "profiles")
    data = {"path": str(home), **info, "profiles": profiles, "config_present": (home / "config.yaml").is_file()}
    if not info["exists"]:
        return Check(
            "hermes_home",
            "Hermes home",
            WARN,
            f"{home} does not exist",
            hint="Install Hermes Agent first, or point [paths] hermes_home at the right directory.",
            data=data,
        )
    return Check(
        "hermes_home",
        "Hermes home",
        OK,
        f"{home} ({len(profiles)} profile(s), config.yaml {'present' if data['config_present'] else 'absent'})",
        data=data,
    )


def check_hermes_cli(cfg: Config) -> Check:
    path = probes.which("hermes")
    if not path:
        return Check("hermes_cli", "Hermes CLI", WARN, "not found on PATH", data={"path": ""})
    code, version = probes.command_output(["hermes", "--version"], cfg.checks.timeout_seconds)
    if code != 0:
        return Check("hermes_cli", "Hermes CLI", WARN, f"version probe failed: {version}", data={"path": path})
    return Check("hermes_cli", "Hermes CLI", OK, f"{version} ({path})", data={"path": path, "version": version})


def check_vault(cfg: Config) -> Check:
    vault = cfg.resolved(cfg.paths.vault)
    info = probes.path_info(vault, cfg.checks.max_scan_entries)
    notes = probes.list_names(vault, suffix=".md")
    raw = cfg.resolved(cfg.paths.raw)
    data = {"path": str(vault), **info, "markdown_at_root": len(notes), "raw_dir": str(raw),
            "raw_exists": raw.is_dir()}
    if not info["exists"]:
        return Check(
            "vault",
            "Markdown vault",
            WARN,
            f"{vault} does not exist",
            hint="Expected on a clean host: apply (milestone 2) proposes a vault layout, "
            "it does not overwrite an existing one.",
            data=data,
        )
    if not info["readable"]:
        return Check("vault", "Markdown vault", FAIL, f"{vault} exists but is not readable", data=data)
    raw_state = "present" if data["raw_exists"] else "absent"
    return Check(
        "vault",
        "Markdown vault",
        OK,
        f"{vault} readable, {len(notes)} markdown file(s) at root, raw/ {raw_state}",
        data=data,
    )


def check_intake(cfg: Config) -> Check:
    raw = cfg.resolved(cfg.paths.raw)
    info = probes.path_info(raw)
    names = probes.list_names(raw)
    data = {"path": str(raw), **info, "adapter": cfg.intake.adapter, "enabled": cfg.intake.enabled,
            "recent_names": names[:5]}
    if not cfg.intake.enabled:
        return Check("intake", "Raw intake", SKIP, "disabled in configuration", data=data)
    if not info["exists"]:
        return Check(
            "intake",
            "Raw intake",
            WARN,
            f"{raw} does not exist",
            hint="Scrib writes authorized raw notes here; create it before the first ingestion.",
            data=data,
        )
    return Check(
        "intake",
        "Raw intake",
        OK,
        f"{raw}: {len(names)} entr{'y' if len(names) == 1 else 'ies'} via {cfg.intake.adapter}",
        data=data,
    )


def check_registry(cfg: Config) -> Check:
    registry = cfg.resolved(cfg.paths.registry)
    count = probes.count_lines(registry, cfg.checks.max_scan_entries)
    data = {"path": str(registry), "exists": registry.is_file(), "lines": count}
    if not registry.is_file():
        return Check(
            "registry",
            "Registry",
            SKIP,
            "no registry yet",
            hint="Built incrementally by ingestion (milestone 2).",
            data=data,
        )
    return Check("registry", "Registry", OK, f"{registry} ({count} record(s))", data=data)


def check_work_dir(cfg: Config) -> Check:
    work = cfg.resolved(cfg.paths.work_dir)
    info = probes.path_info(work)
    data = {"path": str(work), **info}
    if not info["exists"]:
        return Check(
            "work_dir",
            "Work directory",
            SKIP,
            f"{work} absent (will be created by apply)",
            data=data,
        )
    return Check("work_dir", "Work directory", OK, f"{work} present", data=data)


def check_ports(cfg: Config) -> Check:
    parts = urllib.parse.urlsplit(cfg.qdrant.url)
    qdrant_port = parts.port or (443 if parts.scheme == "https" else 6333)
    bind = cfg.serve.bind
    mcp_free = not probes.port_open(bind, cfg.serve.port)
    qdrant_up = probes.port_open(parts.hostname or "127.0.0.1", qdrant_port)
    data = {"qdrant_port": qdrant_port, "qdrant_in_use": qdrant_up,
            "mcp_bind": bind, "mcp_port": cfg.serve.port, "mcp_port_free": mcp_free}
    if qdrant_up:
        return Check("ports", "Ports", OK, f"qdrant :{qdrant_port} in use by the configured endpoint; "
                     f"mcp {bind}:{cfg.serve.port} {'free' if mcp_free else 'in use'}", data=data)
    if not mcp_free:
        return Check(
            "ports",
            "Ports",
            WARN,
            f"{bind}:{cfg.serve.port} is already in use by another service",
            hint="Change [serve] port; apply refuses to overwrite a listening service.",
            data=data,
        )
    return Check("ports", "Ports", OK, f"qdrant :{qdrant_port} free, mcp {bind}:{cfg.serve.port} free", data=data)


def check_disk(cfg: Config) -> Check:
    work = cfg.resolved(cfg.paths.work_dir)
    space = probes.disk_free(work)
    free_gib = space["free"] / GIB
    data = {"free_bytes": space["free"], "total_bytes": space["total"], "free_gib": round(free_gib, 1)}
    if free_gib < 2:
        return Check("disk", "Disk space", FAIL, f"{free_gib:.1f} GiB free", data=data)
    if free_gib < 5:
        return Check("disk", "Disk space", WARN, f"{free_gib:.1f} GiB free", data=data)
    return Check("disk", "Disk space", OK, f"{free_gib:.1f} GiB free", data=data)


def check_versions(cfg: Config) -> Check:
    data = {"qdrant_image_tag": cfg.versions.qdrant_image_tag, "python_min": cfg.versions.python_min}
    if not cfg.versions.qdrant_image_tag:
        return Check(
            "versions",
            "Version pins",
            WARN,
            "Qdrant image tag is not pinned",
            hint="Pinned versions are published after testing (milestone 2); apply refuses to "
            "pull an unpinned image.",
            data=data,
        )
    return Check("versions", "Version pins", OK, f"qdrant {cfg.versions.qdrant_image_tag}", data=data)


def check_config(cfg: Config) -> Check:
    data = {"source": cfg.source or "(built-in defaults)", "warnings": list(cfg.warnings)}
    detail = cfg.source or "built-in defaults"
    if cfg.warnings:
        return Check("config", "Configuration", WARN, f"{detail}; {len(cfg.warnings)} warning(s)",
                     hint="; ".join(cfg.warnings), data=data)
    return Check("config", "Configuration", OK, detail, data=data)


CheckFn = Callable[[Config], Check]

CHECKS: tuple[tuple[str, CheckFn], ...] = (
    ("config", check_config),
    ("os", check_os),
    ("python", check_python),
    ("git", check_git),
    ("docker_cli", check_docker_cli),
    ("docker_daemon", check_docker_daemon),
    ("compose", check_compose),
    ("qdrant", check_qdrant),
    ("credentials", check_credentials),
    ("hermes_home", check_hermes_home),
    ("hermes_cli", check_hermes_cli),
    ("vault", check_vault),
    ("intake", check_intake),
    ("registry", check_registry),
    ("work_dir", check_work_dir),
    ("ports", check_ports),
    ("disk", check_disk),
    ("versions", check_versions),
)


def run(cfg: Config) -> list[Check]:
    """Run every check. Read-only, in order, no exceptions escape."""
    results: list[Check] = []
    for check_id, function in CHECKS:
        try:
            results.append(function(cfg))
        except Exception as exc:  # a probe bug must not abort the whole report
            results.append(
                Check(check_id, check_id.replace("_", " ").title(), FAIL, f"probe crashed: {type(exc).__name__}: {exc}")
            )
    return results


def summarise(checks: list[Check]) -> dict[str, int]:
    summary = {OK: 0, WARN: 0, FAIL: 0, SKIP: 0}
    for check in checks:
        summary[check.status] = summary.get(check.status, 0) + 1
    return summary


def render_text(checks: list[Check], strict: bool = False) -> str:
    width = max(len(check.id) for check in checks) if checks else 10
    lines = ["hermes-bdc-memory doctor  (read-only: no file was written)", ""]
    for check in checks:
        lines.append(f"[{check.status:4}] {check.id:<{width}}  {check.detail}")
        if check.hint and check.status in {WARN, FAIL}:
            lines.append(f"{'':7}{'':<{width}}  -> {check.hint}")
    summary = summarise(checks)
    lines.append("")
    lines.append(
        f"summary: {summary[OK]} ok, {summary[WARN]} warn, {summary[FAIL]} fail, {summary[SKIP]} skipped"
    )
    if strict and summary[WARN]:
        lines.append("strict mode: warnings are treated as failures")
    return "\n".join(lines)


def exit_code(checks: list[Check], strict: bool = False) -> int:
    """0 = usable, 2 = blocking problem on this host."""
    summary = summarise(checks)
    if summary[FAIL]:
        return 2
    if strict and summary[WARN]:
        return 2
    return 0
