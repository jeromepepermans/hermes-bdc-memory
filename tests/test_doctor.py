"""doctor: detection, classification, and the no-writes guarantee."""

from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import sys

from conftest import CLOSED_QDRANT_URL, ROOT, snapshot_tree

from bdc_memory import doctor, probes


def test_every_check_runs_once(synthetic_env):
    checks = doctor.run(synthetic_env.cfg)
    ids = [check.id for check in checks]
    assert len(ids) == len(set(ids))
    assert {"config", "os", "python", "qdrant", "vault", "intake", "disk"} <= set(ids)
    assert all(check.status in {"ok", "warn", "fail", "skip"} for check in checks)


def test_detects_synthetic_hermes_home_and_vault(synthetic_env):
    by_id = {check.id: check for check in doctor.run(synthetic_env.cfg)}
    assert by_id["hermes_home"].status == "ok"
    assert by_id["vault"].status == "ok"
    assert by_id["intake"].status == "ok"
    assert by_id["config"].status == "ok"
    assert by_id["python"].status == "ok"


def test_missing_paths_are_warnings_not_crashes(bare_env):
    cfg = bare_env.write_config() or None
    assert cfg is not None
    cfg = bare_env.cfg
    by_id = {check.id: check for check in doctor.run(cfg)}
    assert by_id["vault"].status == "warn"
    assert by_id["intake"].status == "warn"
    assert by_id["work_dir"].status == "skip"
    assert by_id["disk"].status in {"ok", "warn", "fail"}


def test_unreachable_qdrant_is_a_warning(synthetic_env):
    by_id = {check.id: check for check in doctor.run(synthetic_env.cfg)}
    assert synthetic_env.cfg.qdrant.url == CLOSED_QDRANT_URL
    assert by_id["qdrant"].status == "warn"
    assert by_id["qdrant"].data["reachable"] is False


def test_external_qdrant_on_loopback_is_ok(synthetic_env, healthy_qdrant):
    by_id = {check.id: check for check in doctor.run(synthetic_env.cfg)}
    assert by_id["qdrant"].status == "ok"


def test_non_loopback_qdrant_is_flagged(synthetic_env, monkeypatch, healthy_qdrant):
    synthetic_env.write_config(qdrant_url="http://192.0.2.10:6333")
    monkeypatch.setattr(probes, "is_loopback", lambda host: False)
    by_id = {check.id: check for check in doctor.run(synthetic_env.cfg)}
    assert by_id["qdrant"].status == "warn"
    assert "non-loopback" in by_id["qdrant"].detail


def test_write_credential_in_shell_warns(synthetic_env, monkeypatch):
    monkeypatch.setenv("BDC_TEST_WRITE_KEY", "synthetic-not-a-real-key")
    by_id = {check.id: check for check in doctor.run(synthetic_env.cfg)}
    assert by_id["credentials"].status == "warn"
    assert by_id["credentials"].data["write_key_present_here"] is True


def test_shared_credential_variable_fails_the_check(synthetic_env):
    cfg = synthetic_env.cfg
    broken = dataclasses.replace(
        cfg, qdrant=dataclasses.replace(cfg.qdrant, readonly_key_env=cfg.qdrant.write_key_env)
    )
    check = doctor.check_credentials(broken)
    assert check.status == "fail"


def test_unpinned_versions_are_reported(synthetic_env):
    by_id = {check.id: check for check in doctor.run(synthetic_env.cfg)}
    assert by_id["versions"].status == "warn"
    assert "not pinned" in by_id["versions"].detail


def test_doctor_writes_nothing(synthetic_env):
    before = snapshot_tree(synthetic_env.root)
    doctor.run(synthetic_env.cfg)
    proc = subprocess.run(
        [sys.executable, "-m", "bdc_memory", "doctor", "--config", str(synthetic_env.config_path)],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        check=False,
    )
    assert proc.returncode in (0, 2), proc.stderr
    after = snapshot_tree(synthetic_env.root)
    assert before == after


def test_exit_codes_and_strict_mode(synthetic_env):
    checks = doctor.run(synthetic_env.cfg)
    assert doctor.exit_code(checks) in (0, 2)
    warn = doctor.Check("x", "x", doctor.WARN, "detail")
    assert doctor.exit_code([warn], strict=False) == 0
    assert doctor.exit_code([warn], strict=True) == 2
    assert doctor.exit_code([doctor.Check("y", "y", doctor.FAIL, "boom")]) == 2


def test_json_output_is_machine_readable(synthetic_env):
    proc = subprocess.run(
        [sys.executable, "-m", "bdc_memory", "doctor", "--config", str(synthetic_env.config_path), "--json"],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        check=False,
    )
    payload = json.loads(proc.stdout)
    assert payload["command"] == "doctor"
    assert payload["summary"]["fail"] >= 0
    assert any(check["id"] == "vault" for check in payload["checks"])
