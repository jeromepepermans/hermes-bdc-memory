"""The secret scanner must catch real shapes and ignore placeholders."""

from __future__ import annotations

import importlib.util
import sys

from conftest import ROOT


def load_scanner():
    path = ROOT / "scripts" / "secret_scan.py"
    spec = importlib.util.spec_from_file_location("secret_scan_under_test", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_detects_github_token():
    scanner = load_scanner()
    findings = scanner.scan_text("x.py:1", 'token = "ghp_' + "A" * 36 + '"')
    assert any(finding.rule == "github-token" for finding in findings)


def test_detects_private_key_block():
    scanner = load_scanner()
    header = "-----BEGIN " + "RSA PRIVATE KEY" + "-----"
    findings = scanner.scan_text("id.txt:1", header)
    assert any(finding.rule == "private-key-block" for finding in findings)


def test_detects_credential_assignment():
    scanner = load_scanner()
    # Built at runtime so this test file never contains the secret shape itself.
    value = "Zx81kPq0Lm4Tv7Rw2Yb9Nc6Df3Gh5Jk"
    findings = scanner.scan_text("conf.toml:4", 'api_key = "' + value + '"')
    assert any(finding.rule == "credential-assignment" for finding in findings)


def test_ignores_placeholders_and_variable_names():
    scanner = load_scanner()
    assert scanner.scan_text("a.toml:1", 'api_key = "your-key-here"') == []
    assert scanner.scan_text("b.toml:1", 'api_key_env = "BDC_MEMORY_QDRANT_WRITE_KEY"') == []
    assert scanner.scan_text("c.toml:1", 'qdrant_api_key = "${BDC_MEMORY_QDRANT_WRITE_KEY}"') == []


def test_masks_findings():
    scanner = load_scanner()
    secret = "ghp_" + "B" * 36
    findings = scanner.scan_text("x.py:1", secret)
    assert findings
    assert secret not in findings[0].masked
