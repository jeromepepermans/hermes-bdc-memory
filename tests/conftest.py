"""Shared fixtures: a fully synthetic host and a synthetic corpus.

Nothing here touches a real vault, a real Hermes home, or a real Qdrant.
Every path lives under pytest's ``tmp_path`` and every file is marked
``SYNTHETIC``.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from bdc_memory import config as config_mod  # noqa: E402
from bdc_memory import probes  # noqa: E402

# A port nothing listens on: connection refused immediately, in CI and locally.
CLOSED_QDRANT_URL = "http://127.0.0.1:1"


class SyntheticEnv:
    """A clean-room home directory on a host where nothing is installed."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.hermes_home = root / "home" / ".hermes"
        self.vault = root / "vault"
        self.raw = self.vault / "raw"
        self.wiki = self.vault / "wiki"
        self.registry = self.vault / "registry.jsonl"
        self.work_dir = root / "work"
        self.config_path = root / "config.toml"

    def create(self, *, with_hermes: bool = True, with_notes: int = 2) -> SyntheticEnv:
        if with_hermes:
            (self.hermes_home / "profiles" / "default").mkdir(parents=True, exist_ok=True)
            (self.hermes_home / "config.yaml").write_text(
                "# SYNTHETIC Hermes configuration for tests\n", encoding="utf-8"
            )
            (self.hermes_home / "cron").mkdir(exist_ok=True)
            (self.hermes_home / "cron" / "jobs.json").write_text(
                '{"jobs": [], "SYNTHETIC": true}\n', encoding="utf-8"
            )
        self.raw.mkdir(parents=True, exist_ok=True)
        self.wiki.mkdir(parents=True, exist_ok=True)
        for index in range(with_notes):
            note = f"note-{index + 1:03d}"
            body = f"---\nid: {note}\nsynthetic: true\n---\n\n# {note}\n\nSYNTHETIC note body.\n"
            (self.raw / f"{note}.md").write_text(body, encoding="utf-8")
            (self.wiki / f"{note}.md").write_text(body, encoding="utf-8")
        self.write_config()
        return self

    def write_config(
        self,
        *,
        qdrant_url: str = CLOSED_QDRANT_URL,
        qdrant_tag: str = "",
        port: int = 8799,
        vector_size: int = 0,
        embedding_model: str = "",
        extra: str = "",
    ) -> Path:
        text = f"""# SYNTHETIC test configuration
[paths]
hermes_home = "{self.hermes_home}"
vault = "{self.vault}"
raw = "{self.raw}"
wiki = "{self.wiki}"
registry = "{self.registry}"
work_dir = "{self.work_dir}"

[qdrant]
url = "{qdrant_url}"
collection = "test_notes"
readonly_key_env = "BDC_TEST_READONLY_KEY"
write_key_env = "BDC_TEST_WRITE_KEY"

[intake]
enabled = true
adapter = "scrib"
extensions = [".md", ".txt"]

[retrieval]
direct_read_first = true
hybrid_candidates = 5
context_budget_tokens = 2000
exact_search = true

[index]
vector_size = {vector_size}
distance = "cosine"
embedding_model = "{embedding_model}"

[serve]
transport = "stdio"
mcp_name = "bdc-memory-test"
bind = "127.0.0.1"
port = {port}

[versions]
qdrant_image_tag = "{qdrant_tag}"
python_min = "3.11"

[checks]
timeout_seconds = 2.0
http_timeout_seconds = 0.5
max_scan_entries = 500
{extra}"""
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        self.config_path.write_text(text, encoding="utf-8")
        return self.config_path

    @property
    def cfg(self):
        return config_mod.load(self.config_path)


@pytest.fixture
def synthetic_env(tmp_path: Path) -> SyntheticEnv:
    return SyntheticEnv(tmp_path).create()


@pytest.fixture
def bare_env(tmp_path: Path) -> SyntheticEnv:
    """A host where nothing exists yet and no configuration file was written."""
    return SyntheticEnv(tmp_path)


@pytest.fixture
def healthy_qdrant(monkeypatch):
    """Pretend an existing Qdrant answers /healthz: no socket, no network."""

    def fake(url: str, timeout: float = 3.0) -> dict:
        return {"ok": True, "status": 200, "body": "", "url": url}

    monkeypatch.setattr(probes, "http_get", fake)
    return fake


@pytest.fixture
def corpus_env(tmp_path, monkeypatch):
    """A synthetic vault built from the fixtures, ingested into a stub Qdrant."""
    import shutil

    from stub_qdrant import READ_KEY, WRITE_KEY, StubQdrant

    from bdc_memory import ingest as ingest_mod

    env = SyntheticEnv(tmp_path / "corpus-host").create(with_notes=0)
    for note in sorted((ROOT / "fixtures" / "synthetic" / "corpus").glob("*.md")):
        shutil.copy2(note, env.raw / note.name)

    with StubQdrant() as stub:
        env.write_config(qdrant_url=stub.url, vector_size=384)
        monkeypatch.setenv("BDC_TEST_WRITE_KEY", WRITE_KEY)
        monkeypatch.setenv("BDC_TEST_READONLY_KEY", READ_KEY)
        cfg = env.cfg
        report = ingest_mod.run(cfg)
        assert not report.errors, report.errors
        yield env, stub, cfg


@pytest.fixture(scope="session")
def corpus_dir() -> Path:
    return ROOT / "fixtures" / "synthetic" / "corpus"


def snapshot_tree(root: Path) -> dict[str, tuple[int, int]]:
    """Path -> (size, mtime_ns) for every file, to prove nothing was written."""
    state: dict[str, tuple[int, int]] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            stat = path.stat()
            state[str(path)] = (stat.st_size, stat.st_mtime_ns)
    return state
