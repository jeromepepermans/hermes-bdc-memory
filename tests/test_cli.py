"""CLI contract: exit codes, version, argument handling."""

from __future__ import annotations

import os
import subprocess
import sys

from conftest import ROOT


def run_cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "bdc_memory", *args],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        check=False,
    )


def test_version_flag():
    proc = run_cli("--version")
    assert proc.returncode == 0
    assert "hermes-bdc-memory" in proc.stdout


def test_missing_subcommand_fails():
    proc = run_cli()
    assert proc.returncode != 0


def test_unreadable_config_exits_two(tmp_path):
    proc = run_cli("doctor", "--config", str(tmp_path / "absent.toml"))
    assert proc.returncode == 2
    assert "configuration error" in proc.stderr


def test_doctor_runs_on_a_synthetic_host(synthetic_env):
    proc = run_cli("doctor", "--config", str(synthetic_env.config_path))
    assert proc.returncode in (0, 2), proc.stderr
    assert "read-only" in proc.stdout
    assert "summary:" in proc.stdout


def test_plan_no_diff_hides_hunks(synthetic_env):
    proc = run_cli("plan", "--config", str(synthetic_env.config_path), "--no-diff")
    assert proc.returncode == 0
    assert "--- " not in proc.stdout
    assert "dry run" in proc.stdout
