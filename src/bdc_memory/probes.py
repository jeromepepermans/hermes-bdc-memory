"""Read-only system probes.

Every function in this module is observational: it reads files, asks a local
command for its version, opens a TCP connection, or performs a single HTTP
``GET`` on an explicit health endpoint. Nothing here writes, starts, stops,
pulls, or installs anything.

The functions are deliberately small and dependency-free so tests can
monkeypatch them and so each one can be exercised on its own.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import socket
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_TIMEOUT = 5.0


def os_release() -> dict[str, str]:
    """Identify the host OS without shelling out."""
    info = {
        "system": platform.system(),
        "machine": platform.machine(),
        "release": platform.release(),
        "id": "",
        "version_id": "",
        "pretty": f"{platform.system()} {platform.release()}",
    }
    release_file = Path("/etc/os-release")
    if release_file.is_file():
        try:
            text = release_file.read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        for line in text.splitlines():
            key, _, value = line.partition("=")
            value = value.strip().strip('"')
            if key == "ID":
                info["id"] = value
            elif key == "VERSION_ID":
                info["version_id"] = value
            elif key == "PRETTY_NAME":
                info["pretty"] = value
    return info


def which(name: str) -> str:
    """Path of an executable, or an empty string."""
    return shutil.which(name) or ""


def command_output(command: list[str], timeout: float = DEFAULT_TIMEOUT) -> tuple[int, str]:
    """Run a read-only command; returns ``(returncode, first_line_of_output)``."""
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        return 127, "command not found"
    except subprocess.TimeoutExpired:
        return 124, f"timed out after {timeout:g}s"
    except OSError as exc:
        return 126, str(exc)
    output = (completed.stdout or "").strip() or (completed.stderr or "").strip()
    first_line = output.splitlines()[0] if output else ""
    return completed.returncode, first_line


def http_get(url: str, timeout: float = 3.0) -> dict[str, Any]:
    """Single GET against a health endpoint. Returns a dict, never raises."""
    safe_url = redact_url(url)
    request = urllib.request.Request(safe_url, method="GET", headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read(8192).decode("utf-8", "replace")
            return {"ok": True, "status": response.status, "body": body, "url": safe_url}
    except urllib.error.HTTPError as exc:
        return {"ok": False, "status": exc.code, "body": "", "url": safe_url,
                "error": f"HTTP {exc.code}"}
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return {"ok": False, "status": 0, "body": "", "url": safe_url,
                "error": f"{type(exc).__name__}: {exc}"}


def redact_url(url: str) -> str:
    """Strip credentials and query strings so they never reach logs or output."""
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or ""
    port = f":{parts.port}" if parts.port else ""
    return urllib.parse.urlunsplit((parts.scheme, f"{host}{port}", parts.path, "", ""))


def is_loopback(host: str) -> bool:
    if host in {"localhost", "127.0.0.1", "::1"}:
        return True
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    return all(info[4][0].startswith("127.") or info[4][0] == "::1" for info in infos)


def port_open(host: str, port: int, timeout: float = 0.5) -> bool:
    """True if something accepts TCP connections on host:port."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def path_info(path: Path, max_entries: int = 20000) -> dict[str, Any]:
    """Stat a path and (for directories) count entries, bounded."""
    info: dict[str, Any] = {
        "path": str(path),
        "exists": path.exists(),
        "is_dir": path.is_dir(),
        "is_file": path.is_file(),
        "readable": os.access(path, os.R_OK) if path.exists() else False,
        "entries": 0,
    }
    if info["is_dir"]:
        count = 0
        try:
            for _ in path.rglob("*"):
                count += 1
                if count >= max_entries:
                    break
        except OSError:
            pass
        info["entries"] = count
    return info


def count_lines(path: Path, limit: int = 1_000_000) -> int:
    if not path.is_file():
        return 0
    count = 0
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            for _ in handle:
                count += 1
                if count >= limit:
                    break
    except OSError:
        return count
    return count


def disk_free(path: Path) -> dict[str, int]:
    """Free space of the nearest existing parent, in bytes."""
    probe = path
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    usage = shutil.disk_usage(probe)
    return {"total": usage.total, "used": usage.used, "free": usage.free}


def list_names(path: Path, suffix: str = "", limit: int = 500) -> list[str]:
    """Names only (never file contents) of matching entries."""
    if not path.is_dir():
        return []
    try:
        names = [entry.name for entry in sorted(path.iterdir()) if entry.name.endswith(suffix)]
    except OSError:
        return []
    return names[:limit]


def json_file(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
