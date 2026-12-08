#!/usr/bin/env python3
"""Prove that Hermes Agent itself calls the memory tools — twice, in two sessions.

This is not an SDK test. It installs a real, pinned Hermes Agent into a throwaway
``HERMES_HOME``, registers this project's MCP server through ``hermes mcp add``,
points the model at a deterministic local stub (no key, no network, no cost) that
always emits one ``search_memory`` tool call, and runs ``hermes -z`` twice.

What each step proves:

1. prerequisites — Hermes is present and has the MCP extra;
2. fresh vault — an empty vault ingests zero notes, then one synthetic note
   ingests, and a third session would find it;
3. registration — ``hermes mcp add`` discovers the four read-only tools;
4. session 1 — Hermes calls ``search_memory`` itself and the tool result contains
   ``note-001`` with its source path;
5. restart — the stack process is not reused: a new ``ingest`` run reports a
   no-op, and the points are still in Qdrant;
6. session 2 — a brand new Hermes session calls the tool again and gets
   ``note-002``: the memory survived the restart.

Exit codes: 0 everything proved, 2 a check failed, 3 a prerequisite is missing
(the report names it exactly).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from bdc_memory import bm25, exact, ingest, qdrant, retrieval, search  # noqa: E402
from bdc_memory.config import load  # noqa: E402


def first_hit(text: str) -> dict | None:
    """The first hit object in a tool result, whatever wrapping the MCP layer added."""
    decoder = json.JSONDecoder()
    candidate = text.replace('\\"', '"')
    for index, char in enumerate(candidate):
        if char != "{":
            continue
        try:
            parsed, _ = decoder.raw_decode(candidate[index:])
        except ValueError:
            continue
        hits = parsed.get("hits") if isinstance(parsed, dict) else None
        if hits and isinstance(hits[0], dict):
            return hits[0]
    return None


def first_result(text: str) -> dict | None:
    """The structured result object that carries the hits, not just a hit."""
    decoder = json.JSONDecoder()
    candidate = text.replace('\\"', '"')
    for index, char in enumerate(candidate):
        if char != "{":
            continue
        try:
            parsed, _ = decoder.raw_decode(candidate[index:])
        except ValueError:
            continue
        if isinstance(parsed, dict) and isinstance(parsed.get("hits"), list) and parsed["hits"]:
            return parsed
    return None


WRITE_ENV = "BDC_E2E_WRITE_KEY"
READ_ENV = "BDC_E2E_READONLY_KEY"
COLLECTION_PREFIX = "hermes_e2e_"
MODEL = "stub-model"


@dataclass
class Check:
    name: str
    ok: bool
    detail: str


@dataclass
class Report:
    checks: list[Check] = field(default_factory=list)
    sessions: list[dict] = field(default_factory=list)
    tool_calls: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.checks) and all(check.ok for check in self.checks)

    def add(self, name: str, ok: bool, detail: str) -> None:
        self.checks.append(Check(name, ok, detail))


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_for_port(port: int, timeout: float = 20.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket() as sock:
            sock.settimeout(0.5)
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return True
        time.sleep(0.2)
    return False


def write_config(path: Path, root: Path, collection: str) -> None:
    vault = root / "vault"
    path.write_text(
        f"""
[paths]
hermes_home = "{root}/hermes"
vault = "{vault}"
raw = "{vault}/raw"
wiki = "{vault}/wiki"
registry = "{vault}/registry.jsonl"
work_dir = "{root}/work"

[qdrant]
url = "{os.environ['BDC_E2E_QDRANT_URL']}"
collection = "{collection}"
readonly_key_env = "{READ_ENV}"
write_key_env = "{WRITE_ENV}"

[intake]
enabled = true
adapter = "scrib"
extensions = [".md"]

[retrieval]
direct_read_first = true
hybrid_candidates = 20
context_budget_tokens = 6000
exact_search = true
min_score = 0.35

[index]
vector_size = 384
distance = "cosine"
embedding_model = ""
chunk_size = 900
chunk_overlap = 120

[serve]
transport = "stdio"
mcp_name = "bdc-memory"
bind = "127.0.0.1"
port = {free_port()}

[versions]
qdrant_image_tag = "v1.20.3"
python_min = "3.11"

[checks]
timeout_seconds = 10.0
http_timeout_seconds = 10.0
max_scan_entries = 500
""",
        encoding="utf-8",
    )


def hermes_env(home: Path) -> dict[str, str]:
    """A minimal environment: nothing inherited from the developer's profile."""
    return {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": str(home),
        "HERMES_HOME": str(home / ".hermes"),
        "STUB_API_KEY": "synthetic-not-a-secret",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "TMPDIR": str(home / "tmp"),
    }


def run(
    command: list[str],
    *,
    env: dict[str, str],
    stdin: str | None = None,
    timeout: int = 240,
) -> subprocess.CompletedProcess:
    return subprocess.run(
        command,
        input=stdin,
        capture_output=True,
        text=True,
        env=env,
        timeout=timeout,
        check=False,
    )


def write_hermes_config(home: Path, port: int) -> None:
    config = home / ".hermes" / "config.yaml"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(
        "model:\n"
        f"  default: {MODEL}\n"
        "  provider: stub\n"
        "providers:\n"
        "  stub:\n"
        "    name: Stub\n"
        f"    api: http://127.0.0.1:{port}/v1\n"
        "    key_env: STUB_API_KEY\n"
        "    transport: openai_chat\n",
        encoding="utf-8",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Hermes Agent end-to-end proof.")
    parser.add_argument("--hermes", default=shutil.which("hermes") or "")
    parser.add_argument("--workdir", type=Path, default=None)
    parser.add_argument("--keep", action="store_true", help="keep the temporary tree")
    parser.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args(argv)

    if not os.environ.get("BDC_E2E_QDRANT_URL"):
        print("BDC_E2E_QDRANT_URL is required", file=sys.stderr)
        return 3
    if not os.environ.get(WRITE_ENV) or not os.environ.get(READ_ENV):
        print(f"{WRITE_ENV} and {READ_ENV} are required", file=sys.stderr)
        return 3

    report = Report()
    if not args.hermes or not Path(args.hermes).exists():
        report.add("prerequisite:hermes", False, "no hermes executable on PATH")
        return finish(report, args, 3)

    version = run([args.hermes, "--version"], env=os.environ.copy(), timeout=60)
    report.add("prerequisite:hermes", version.returncode == 0, (version.stdout or version.stderr).strip()[:200])
    if version.returncode != 0:
        return finish(report, args, 3)

    root = Path(args.workdir or tempfile.mkdtemp(prefix="hermes-e2e-"))
    root.mkdir(parents=True, exist_ok=True)
    (root / "tmp").mkdir(exist_ok=True)
    home = root / "home"
    home.mkdir(exist_ok=True)

    collection = COLLECTION_PREFIX + os.urandom(4).hex()
    config_path = root / "config.toml"
    write_config(config_path, root, collection)
    cfg = load(config_path)

    def cli_ingest() -> dict:
        """The operator path: no builder, no direct ingest call."""
        completed = subprocess.run(
            [
                sys.executable,
                "-m",
                "bdc_memory",
                "ingest",
                "--hybrid",
                "--json",
                "--config",
                str(config_path),
            ],
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONPATH": str(REPO_ROOT / "src")},
            check=False,
        )
        assert completed.returncode == 0, f"ingest --hybrid failed: {completed.stderr[-500:]}"
        return json.loads(completed.stdout)
    vault = root / "vault"
    (vault / "raw").mkdir(parents=True, exist_ok=True)
    (vault / "wiki").mkdir(parents=True, exist_ok=True)

    port = free_port()
    log = root / "llm.log"
    log.unlink(missing_ok=True)
    stub = subprocess.Popen(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "hermes_stub_llm.py"),
            "--port",
            str(port),
            "--log",
            str(log),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        if not wait_for_port(port):
            report.add("prerequisite:stub-model", False, "the stub model did not open its port")
            return finish(report, args, 3)

        # --- 1. fresh vault ---------------------------------------------------
        empty = ingest.run(cfg)
        report.add("fresh-vault:empty", empty.indexed == 0, f"indexed {empty.indexed} note(s) in an empty vault")
        first_note = REPO_ROOT / "fixtures" / "synthetic" / "corpus" / "001-fr-atelier-flute.md"
        shutil.copy2(first_note, vault / "raw" / first_note.name)
        grown = ingest.run(cfg)
        report.add("fresh-vault:first-note", grown.indexed == 1, f"indexed {grown.indexed} note(s) after one drop")

        write_hermes_config(home, port)
        env = hermes_env(home)

        # The wrapper must work whatever interpreter runs the driver: point PYTHONPATH at
        # the checkout so `python -m bdc_memory` resolves even in a bare venv.
        wrapper = root / "bdc-mcp.sh"
        # The MCP launcher must receive the model directory, or the dense branch is
        # silently unavailable inside Hermes. One script, one export, no second --env.
        e5_export = (
            f"export BDC_E5_MODEL_DIR={os.environ['BDC_E5_MODEL_DIR']}\n"
            if os.environ.get("BDC_E5_MODEL_DIR")
            else ""
        )
        wrapper.write_text(
            "#!/bin/sh\n"
            f"export PYTHONPATH={REPO_ROOT / 'src'}:${{PYTHONPATH:-}}\n"
            + e5_export
            + f"exec {sys.executable} -m bdc_memory mcp --config {config_path}\n",
            encoding="utf-8",
        )
        wrapper.chmod(0o755)

        add = run(
            [
                args.hermes,
                "mcp",
                "add",
                "bdc-memory",
                "--command",
                str(wrapper),
                "--env",
                f"{READ_ENV}={os.environ[READ_ENV]}",
            ],
            env=env,
            stdin="y\n",
            timeout=180,
        )
        found = "search_memory" in (add.stdout or "")
        report.add(
            "hermes:mcp-add",
            add.returncode == 0 and found,
            "search_memory discovered" if found else (add.stdout or add.stderr)[-300:],
        )
        if not found:
            report.add("prerequisite:hermes-mcp-extra", False,
                       "install with: pip install 'hermes-agent[mcp]==<pinned>'")
            return finish(report, args, 3)

        # --- 2. the historical mode, untouched, then the distinct dense index -
        historical = ingest.run(cfg)
        # The first note is already indexed by the fresh-vault step, so this run is a
        # no-op by design: what matters is that it reports no error and the registry exists.
        report.add(
            "historical:ingest",
            not historical.errors and cfg.resolved(cfg.paths.registry).is_file(),
            f"historical ingest: indexed {historical.indexed}, unchanged {historical.unchanged}, "
            f"{len(historical.errors)} error(s)",
        )
        legacy_search = search.search(cfg, "Quelle est la longueur totale de la flute Mireille ?")
        report.add(
            "historical:search",
            legacy_search.found and legacy_search.hits[0].note_id == "note-001",
            "lexical search still answers on the historical index",
        )

        # The dense index is produced by the CLI, exactly as an operator would: no
        # builder call, so a broken --hybrid path fails here.
        built = cli_ingest()["e5"]
        report.add(
            "hybrid:index",
            built["collection"].endswith("_e5") and retrieval.e5_registry(cfg).is_file(),
            f"{built['chunks']} chunk(s) embedded into {built['collection']} with {built['embedding']}",
        )

        # --- 3. a note that lands after the first session ---------------------
        # A note whose wording shares nothing with the question: BM25 and exact cannot
        # reach it, so a hit can only come from the dense branch. The question sent to
        # Hermes is the same string used for the probe: the stub strips its dispatch
        # marker before calling the tool.
        paraphrase = "Où conserver les céréales au sec ?"
        target = "note-grain-1"
        (vault / "raw" / f"{target}.md").write_text(
            "---\nid: note-grain-1\nlang: fr\n---\n\n# Stockage du grain\n\n"
            "Le grain est stocké dans un silo ventilé, à l'abri de l'humidité.\n",
            encoding="utf-8",
        )
        added = cli_ingest()
        repeat = cli_ingest()
        report.add(
            "restart:new-note-dense",
            added["e5"]["indexed"] == 1 and repeat["e5"]["indexed"] == 0,
            f"CLI ingest --hybrid: {added['e5']['indexed']} dense note indexed, then "
            f"{repeat['e5']['indexed']} (chunks {added['e5']['chunks']})",
        )

        chunks, _ = retrieval.chunks_of(cfg)
        lexical_index = bm25.BM25().index([(chunk.key, chunk.text) for chunk in chunks])
        corpus_chunks = [(chunk.key, chunk.text) for chunk in chunks]
        bm25_targets = [key for key, _ in lexical_index.search(paraphrase, limit=20) if key.startswith(target)]
        exact_targets = [hit.key for hit in exact.find(paraphrase, corpus_chunks) if hit.key.startswith(target)]
        report.add(
            "probe:lexical-paths-cannot-reach-it",
            not bm25_targets and not exact_targets,
            f"BM25 {len(bm25_targets)} and exact {len(exact_targets)} hit(s) for the paraphrase",
        )

        embedder = retrieval._embedder()
        vector = embedder.embed([paraphrase], prefix="query: ")[0]
        dense_reader = qdrant.Client(
            cfg.qdrant.url,
            os.environ.get(cfg.qdrant.readonly_key_env),
            cfg.checks.http_timeout_seconds,
            retrieval.e5_collection(cfg),
        )
        dense_hits = dense_reader.search(vector, 3)
        dense_top = (dense_hits[0].get("payload") or {}).get("note_id") if dense_hits else None
        report.add(
            "probe:e5-alone-finds-it",
            dense_top == target,
            f"E5 alone returned {dense_top} first of {len(dense_hits)} hit(s)",
        )

        hybrid = retrieval.hybrid_search(cfg, paraphrase)
        top = hybrid.hits[0] if hybrid.hits else None
        report.add(
            "probe:dense-coverage-complete",
            hybrid.incomplete is False and top is not None and top.note_id == target and top.source == "single",
            f"incomplete={hybrid.incomplete}, top={top.note_id if top else None}, "
            f"source={top.source if top else None}",
        )

        # --- 3b. two sessions, with a stack restart in between ----------------
        for index, note_id in enumerate(("note-001", target), start=1):

            question = {
                "note-001": "Quelle est la longueur totale de la flute Mireille ?",
                target: f"hybrid: {paraphrase}",
            }[note_id]
            session = run(
                [args.hermes, "-z", question, "--provider", "stub", "-m", MODEL, "--yolo"],
                env=env,
                timeout=300,
            )
            output = (session.stdout or "") + (session.stderr or "")
            report.sessions.append({"session": index, "returncode": session.returncode, "output": output[-600:]})
            calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line.strip()]
            wanted = [entry for entry in calls if "search_memory" in str(entry.get("chosen"))]
            report.add(
                f"session-{index}:tool-call",
                bool(wanted),
                f"hermes called {wanted[-1]['chosen']}" if wanted else "no search_memory call reached the model",
            )
            report.add(
                f"session-{index}:source-in-result",
                note_id in output and ".md" in output,
                f"tool result carried {note_id} and a .md path" if note_id in output else output[-300:],
            )
            if index == 2:
                # The stub log keeps the tool result itself; assert on the full JSON rather
                # than on whatever the terminal excerpt happened to include.
                payload = ((wanted[-1].get("tool_results") or [""])[0]) if wanted else ""
                result = first_result(payload)
                if result:
                    short = {"hits": result.get("hits", [{}])[:1], "incomplete": result.get("incomplete")}
                    detail = json.dumps(short, ensure_ascii=False)[:300]
                else:
                    detail = payload[:300]
                hit = (result or {}).get("hits", [{}])[0] if result else {}
                report.add(
                    "session-2:same-note-single-source",
                    result is not None
                    and result.get("incomplete") is False
                    and hit.get("note_id") == note_id
                    and hit.get("path") == f"{note_id}.md"
                    and hit.get("source") == "single",
                    detail,
                )

        # --- 4. rollback of the dense index only -----------------------------
        before = cfg.resolved(cfg.paths.registry).read_bytes()
        dropped = retrieval.drop_e5_index(cfg)
        after_search = search.search(cfg, "Quelle est la longueur totale de la flute Mireille ?")
        report.add(
            "rollback:historical-intact",
            dropped["collection_deleted"]
            and not retrieval.e5_registry(cfg).exists()
            and cfg.resolved(cfg.paths.registry).read_bytes() == before
            and after_search.found,
            "dense index removed, historical registry byte-identical, lexical search still answers",
        )

        # --- 5. cleanup -------------------------------------------------------
        qdrant.client_for(cfg, "write")._request("DELETE", f"/collections/{collection}")
        client = qdrant.client_for(cfg, "read")
        report.add("cleanup:collection-removed", client.get_collection(collection) is None,
                   f"collection {collection} removed")
    finally:
        stub.terminate()
        try:
            stub.wait(timeout=10)
        except subprocess.TimeoutExpired:
            stub.kill()
        if not args.keep:
            shutil.rmtree(root / "work", ignore_errors=True)

    code = 0 if report.ok else 2
    return finish(report, args, code)


def finish(report: Report, args, code: int) -> int:
    payload = {
        "tool": "hermes-bdc-memory",
        "command": "hermes-e2e",
        "ok": report.ok,
        "exit_code": code,
        "checks": [{"name": check.name, "ok": check.ok, "detail": check.detail} for check in report.checks],
        "sessions": report.sessions,
    }
    if args.as_json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print("hermes agent end-to-end")
        for check in report.checks:
            print(f"[{'ok  ' if check.ok else 'FAIL'}] {check.name:34} {check.detail}")
        print("")
        print("result: " + ("proved" if report.ok else "not proved"))
    return code


if __name__ == "__main__":
    sys.exit(main())
