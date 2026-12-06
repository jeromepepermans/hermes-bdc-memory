"""Configuration loading for hermes-bdc-memory.

Configuration is a single TOML file read with the standard library
(``tomllib``, Python 3.11+). Every value has a safe default so ``doctor`` and
``plan`` work on a machine where nothing has been installed yet.

Precedence:
1. explicit ``--config PATH``
2. ``HERMES_BDC_MEMORY_CONFIG``
3. ``~/.config/hermes-bdc-memory/config.toml`` (if it exists)
4. built-in defaults
"""

from __future__ import annotations

import dataclasses
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_CONFIG_ENV = "HERMES_BDC_MEMORY_CONFIG"

# Qdrant distance names, lower-case in configuration, canonical in the API.
DISTANCES = {"cosine": "Cosine", "dot": "Dot", "euclid": "Euclid", "manhattan": "Manhattan"}
DEFAULT_CONFIG_PATH = "~/.config/hermes-bdc-memory/config.toml"


class ConfigError(ValueError):
    """Raised when a configuration file is unreadable or carries an invalid value."""


@dataclass(frozen=True)
class Paths:
    """Filesystem locations. All values accept ``~`` and ``$VARS``."""

    hermes_home: str = "~/.hermes"
    vault: str = "~/hermes-bdc-memory/vault"
    raw: str = "~/hermes-bdc-memory/vault/raw"
    wiki: str = "~/hermes-bdc-memory/vault/wiki"
    registry: str = "~/hermes-bdc-memory/vault/registry.jsonl"
    work_dir: str = "~/.local/share/hermes-bdc-memory"


@dataclass(frozen=True)
class Qdrant:
    """Vector store endpoint. Read and write credentials are separate by design."""

    url: str = "http://127.0.0.1:6333"
    collection: str = "bdc_notes"
    readonly_key_env: str = "BDC_MEMORY_QDRANT_READONLY_KEY"
    write_key_env: str = "BDC_MEMORY_QDRANT_WRITE_KEY"


@dataclass(frozen=True)
class Intake:
    """Authorized raw intake (Scrib writes raw notes; nothing else does)."""

    enabled: bool = True
    adapter: str = "scrib"
    extensions: tuple[str, ...] = (".md", ".markdown", ".txt")


@dataclass(frozen=True)
class Retrieval:
    """Read-first hybrid retrieval policy."""

    direct_read_first: bool = True
    hybrid_candidates: int = 20
    context_budget_tokens: int = 6000
    exact_search: bool = True
    min_score: float = 0.35


@dataclass(frozen=True)
class Serve:
    """MCP Lite read path. Loopback by default."""

    transport: str = "stdio"
    mcp_name: str = "bdc-memory"
    bind: str = "127.0.0.1"
    port: int = 8765


@dataclass(frozen=True)
class Index:
    """Vector index parameters.

    ``vector_size = 0`` means the embedding model is not pinned yet: ``apply``
    then defers collection creation instead of guessing a dimension.
    """

    vector_size: int = 0
    distance: str = "cosine"
    embedding_model: str = ""
    chunk_size: int = 900
    chunk_overlap: int = 120


@dataclass(frozen=True)
class Versions:
    """Pinned versions. Empty means "not pinned yet" and blocks ``apply``."""

    qdrant_image_tag: str = ""
    python_min: str = "3.11"


@dataclass(frozen=True)
class Checks:
    """Timeouts and scan limits used by read-only probes."""

    timeout_seconds: float = 5.0
    http_timeout_seconds: float = 3.0
    max_scan_entries: int = 20000


@dataclass(frozen=True)
class Config:
    """Fully resolved configuration."""

    paths: Paths = field(default_factory=Paths)
    qdrant: Qdrant = field(default_factory=Qdrant)
    intake: Intake = field(default_factory=Intake)
    retrieval: Retrieval = field(default_factory=Retrieval)
    index: Index = field(default_factory=Index)
    serve: Serve = field(default_factory=Serve)
    versions: Versions = field(default_factory=Versions)
    checks: Checks = field(default_factory=Checks)
    source: str = ""
    warnings: tuple[str, ...] = ()

    def resolved(self, value: str) -> Path:
        """Expand ``~``/``$VARS`` and return an absolute path."""
        return Path(os.path.expandvars(os.path.expanduser(value))).absolute()

    @property
    def config_target(self) -> Path:
        """Where ``apply`` would write the active configuration."""
        return self.resolved(self.paths.work_dir) / "config.toml"

    def as_dict(self) -> dict[str, Any]:
        data = dataclasses.asdict(self)
        data["warnings"] = list(self.warnings)
        return data


def _resolve_config_path(explicit: str | Path | None) -> Path | None:
    if explicit:
        return Path(explicit).expanduser()
    env_path = os.environ.get(DEFAULT_CONFIG_ENV, "").strip()
    if env_path:
        return Path(env_path).expanduser()
    candidate = Path(DEFAULT_CONFIG_PATH).expanduser()
    return candidate if candidate.is_file() else None


def _coerce(section: str, name: str, value: Any, default: Any) -> Any:
    """Validate one TOML value against the type of its default."""
    where = f"[{section}] {name}"
    if isinstance(default, bool):
        if not isinstance(value, bool):
            raise ConfigError(f"{where}: expected a boolean, got {type(value).__name__}")
        return value
    if isinstance(default, tuple):
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise ConfigError(f"{where}: expected a list of strings")
        return tuple(value)
    if isinstance(default, float):
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ConfigError(f"{where}: expected a number, got {type(value).__name__}")
        return float(value)
    if isinstance(default, int):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ConfigError(f"{where}: expected an integer, got {type(value).__name__}")
        return value
    if isinstance(default, str):
        if not isinstance(value, str):
            raise ConfigError(f"{where}: expected a string, got {type(value).__name__}")
        return value
    raise ConfigError(f"{where}: unsupported default type {type(default).__name__}")


def _build(cls: type, section: str, data: dict[str, Any], warnings: list[str]) -> Any:
    raw = data.get(section, {})
    if not isinstance(raw, dict):
        raise ConfigError(f"[{section}]: expected a table")
    kwargs: dict[str, Any] = {}
    known = {f.name for f in dataclasses.fields(cls)}
    for name, value in raw.items():
        if name not in known:
            warnings.append(f"[{section}] {name}: unknown key ignored")
            continue
        default = next(f for f in dataclasses.fields(cls) if f.name == name).default
        kwargs[name] = _coerce(section, name, value, default)
    return cls(**kwargs)


def load(path: str | Path | None = None) -> Config:
    """Load configuration, or return defaults when no file is present."""
    warnings: list[str] = []
    cfg_path = _resolve_config_path(path)
    data: dict[str, Any] = {}
    if cfg_path is not None:
        if not cfg_path.is_file():
            raise ConfigError(f"configuration file not found: {cfg_path}")
        try:
            with cfg_path.open("rb") as handle:
                data = tomllib.load(handle)
        except (OSError, tomllib.TOMLDecodeError) as exc:
            raise ConfigError(f"cannot read {cfg_path}: {exc}") from exc

    known_sections = {
        "paths",
        "qdrant",
        "intake",
        "retrieval",
        "index",
        "serve",
        "versions",
        "checks",
    }
    for key in data:
        if key not in known_sections:
            warnings.append(f"[{key}]: unknown section ignored")

    cfg = Config(
        paths=_build(Paths, "paths", data, warnings),
        qdrant=_build(Qdrant, "qdrant", data, warnings),
        intake=_build(Intake, "intake", data, warnings),
        retrieval=_build(Retrieval, "retrieval", data, warnings),
        index=_build(Index, "index", data, warnings),
        serve=_build(Serve, "serve", data, warnings),
        versions=_build(Versions, "versions", data, warnings),
        checks=_build(Checks, "checks", data, warnings),
        source=str(cfg_path) if cfg_path else "",
        warnings=tuple(warnings),
    )
    _validate(cfg)
    return cfg


def _validate(cfg: Config) -> None:
    if cfg.qdrant.readonly_key_env == cfg.qdrant.write_key_env:
        raise ConfigError(
            "[qdrant] readonly_key_env and write_key_env must be different variables: "
            "the read path must never be able to write"
        )
    if cfg.serve.port < 1 or cfg.serve.port > 65535:
        raise ConfigError("[serve] port must be between 1 and 65535")
    if cfg.retrieval.context_budget_tokens < 500:
        raise ConfigError("[retrieval] context_budget_tokens must be >= 500")
    if not 0.0 <= cfg.retrieval.min_score <= 1.0:
        raise ConfigError("[retrieval] min_score must be between 0 and 1")
    if not 0 <= cfg.index.vector_size <= 65536:
        raise ConfigError("[index] vector_size must be between 0 and 65536 (0 = not pinned)")
    if cfg.index.distance not in DISTANCES:
        raise ConfigError(f"[index] distance must be one of {', '.join(sorted(DISTANCES))}")
    if not 200 <= cfg.index.chunk_size <= 8000:
        raise ConfigError("[index] chunk_size must be between 200 and 8000")
    if not 0 <= cfg.index.chunk_overlap < cfg.index.chunk_size:
        raise ConfigError("[index] chunk_overlap must be >= 0 and smaller than chunk_size")


def render_toml(cfg: Config) -> str:
    """Canonical TOML for ``apply`` to write. Deterministic, comments included."""
    sections: list[tuple[str, dict[str, Any]]] = [
        (
            "paths",
            {
                "hermes_home": cfg.paths.hermes_home,
                "vault": cfg.paths.vault,
                "raw": cfg.paths.raw,
                "wiki": cfg.paths.wiki,
                "registry": cfg.paths.registry,
                "work_dir": cfg.paths.work_dir,
            },
        ),
        (
            "qdrant",
            {
                "url": cfg.qdrant.url,
                "collection": cfg.qdrant.collection,
                "readonly_key_env": cfg.qdrant.readonly_key_env,
                "write_key_env": cfg.qdrant.write_key_env,
            },
        ),
        (
            "intake",
            {
                "enabled": cfg.intake.enabled,
                "adapter": cfg.intake.adapter,
                "extensions": list(cfg.intake.extensions),
            },
        ),
        (
            "retrieval",
            {
                "direct_read_first": cfg.retrieval.direct_read_first,
                "hybrid_candidates": cfg.retrieval.hybrid_candidates,
                "context_budget_tokens": cfg.retrieval.context_budget_tokens,
                "exact_search": cfg.retrieval.exact_search,
                "min_score": cfg.retrieval.min_score,
            },
        ),
        (
            "index",
            {
                "vector_size": cfg.index.vector_size,
                "distance": cfg.index.distance,
                "embedding_model": cfg.index.embedding_model,
                "chunk_size": cfg.index.chunk_size,
                "chunk_overlap": cfg.index.chunk_overlap,
            },
        ),
        (
            "serve",
            {
                "transport": cfg.serve.transport,
                "mcp_name": cfg.serve.mcp_name,
                "bind": cfg.serve.bind,
                "port": cfg.serve.port,
            },
        ),
        (
            "versions",
            {
                "qdrant_image_tag": cfg.versions.qdrant_image_tag,
                "python_min": cfg.versions.python_min,
            },
        ),
        (
            "checks",
            {
                "timeout_seconds": cfg.checks.timeout_seconds,
                "http_timeout_seconds": cfg.checks.http_timeout_seconds,
                "max_scan_entries": cfg.checks.max_scan_entries,
            },
        ),
    ]
    lines = [
        "# hermes-bdc-memory configuration",
        "# Generated by: hermes-bdc-memory plan / apply",
        "# No secrets here: credential *variable names* only.",
        "",
    ]
    for name, values in sections:
        lines.append(f"[{name}]")
        for key, value in values.items():
            lines.append(f"{key} = {_toml_value(value)}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return str(value)
    if isinstance(value, list | tuple):
        return "[" + ", ".join(_toml_value(item) for item in value) + "]"
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'
