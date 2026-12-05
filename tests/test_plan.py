"""plan: dry run, diffs, interruption points, no-op detection, digest."""

from __future__ import annotations

import json
import os
import subprocess
import sys

from conftest import ROOT, snapshot_tree

from bdc_memory import config as config_mod
from bdc_memory import plan as plan_mod


def test_component_list_is_stable(synthetic_env):
    planned = plan_mod.build(synthetic_env.cfg)
    assert [component.id for component in planned.components] == [
        "layout",
        "config",
        "qdrant_stack",
        "collection",
        "mcp",
        "intake",
        "backup",
    ]
    assert all(component.state for component in planned.components)


def test_fresh_host_proposes_a_config_file_and_a_diff(synthetic_env):
    planned = plan_mod.build(synthetic_env.cfg)
    config = next(component for component in planned.components if component.id == "config")
    assert config.state == plan_mod.MISSING
    assert config.actions[0].kind == plan_mod.CREATE
    assert config.diff.startswith("---")
    assert "[qdrant]" in config.diff


def test_unpinned_qdrant_image_blocks_the_stack(synthetic_env):
    planned = plan_mod.build(synthetic_env.cfg)
    stack = next(component for component in planned.components if component.id == "qdrant_stack")
    assert stack.state == plan_mod.PENDING
    assert "not pinned" in stack.blocked_reason
    assert stack.diff == ""


def test_pinned_image_renders_a_loopback_compose_file(synthetic_env):
    synthetic_env.write_config(qdrant_tag="v0.0.0-test")
    planned = plan_mod.build(synthetic_env.cfg)
    stack = next(component for component in planned.components if component.id == "qdrant_stack")
    assert stack.state == plan_mod.MISSING
    assert "qdrant/qdrant:v0.0.0-test" in stack.diff
    assert '"127.0.0.1:6333:6333"' in stack.diff
    assert stack.interruptions, "starting a container must be an interruption point"


def test_existing_qdrant_is_left_alone(synthetic_env, healthy_qdrant):
    planned = plan_mod.build(synthetic_env.cfg)
    stack = next(component for component in planned.components if component.id == "qdrant_stack")
    assert stack.state == plan_mod.EXTERNAL
    assert all(action.kind == plan_mod.SKIP for action in stack.actions)


def test_existing_config_with_drift_shows_a_unified_diff(synthetic_env):
    cfg = synthetic_env.cfg
    cfg.config_target.parent.mkdir(parents=True, exist_ok=True)
    cfg.config_target.write_text("# hand written\n[paths]\nvault = \"/srv/other\"\n", encoding="utf-8")
    planned = plan_mod.build(cfg)
    config = next(component for component in planned.components if component.id == "config")
    assert config.actions[0].kind == plan_mod.MODIFY
    assert "--- " in config.diff and "+++ " in config.diff
    assert "-vault = \"/srv/other\"" in config.diff
    assert str(cfg.config_target) in config.backup


def test_converged_host_is_a_no_op(synthetic_env):
    cfg = synthetic_env.cfg
    work = cfg.resolved(cfg.paths.work_dir)
    for name in ("config", "state", "state/qdrant", "corpus", "logs"):
        (work / name).mkdir(parents=True, exist_ok=True)
    cfg.config_target.write_text(config_mod.render_toml(cfg), encoding="utf-8")
    planned = plan_mod.build(cfg)
    assert planned.no_op is True
    assert {component.id for component in planned.pending} == {"qdrant_stack", "collection"}


def test_plan_writes_nothing(synthetic_env):
    before = snapshot_tree(synthetic_env.root)
    planned = plan_mod.build(synthetic_env.cfg)
    plan_mod.render_text(planned)
    plan_mod.render_json(planned)
    assert snapshot_tree(synthetic_env.root) == before


def test_digest_is_deterministic_and_sensitive(synthetic_env):
    first = plan_mod.build(synthetic_env.cfg).digest
    second = plan_mod.build(synthetic_env.cfg).digest
    assert first == second
    assert first.startswith("sha256:")
    synthetic_env.write_config(port=8801)
    assert plan_mod.build(synthetic_env.cfg).digest != first


def test_render_text_states_it_is_a_dry_run(synthetic_env):
    text = plan_mod.render_text(plan_mod.build(synthetic_env.cfg))
    assert "dry run" in text
    assert "approval digest" in text
    assert "interruption requiring approval" in text


def test_cli_output_writes_only_the_requested_file(synthetic_env):
    before = snapshot_tree(synthetic_env.root)
    target = synthetic_env.root.parent / "plan-output" / "plan.txt"
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "bdc_memory",
            "plan",
            "--config",
            str(synthetic_env.config_path),
            "--output",
            str(target),
        ],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert target.is_file()
    assert snapshot_tree(synthetic_env.root) == before


def test_plan_json_is_valid(synthetic_env):
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "bdc_memory",
            "plan",
            "--config",
            str(synthetic_env.config_path),
            "--json",
        ],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        check=False,
    )
    payload = json.loads(proc.stdout)
    assert payload["command"] == "plan"
    assert payload["digest"].startswith("sha256:")
    assert isinstance(payload["components"], list)
