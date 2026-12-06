#!/usr/bin/env python3
"""Fetch the pinned E5 ONNX snapshot and verify every checksum.

Downloads only the files named in ``models/e5-small.json`` at the pinned revision,
then refuses to finish if a sha256 does not match. No key, no account, no fee.

    python3 scripts/fetch_e5.py --into ~/.cache/bdc-e5
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from bdc_memory.dense_e5 import ModelManifest  # noqa: E402

MANIFEST = ROOT / "models" / "e5-small.json"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch and verify the pinned E5 ONNX files.")
    parser.add_argument("--into", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    args = parser.parse_args(argv)

    manifest = ModelManifest.load(args.manifest)
    args.into.mkdir(parents=True, exist_ok=True)
    for name, expected in manifest.files.items():
        target = args.into / name
        remote = manifest.remote.get(name, name)
        url = f"https://huggingface.co/{manifest.repository}/resolve/{manifest.revision}/{remote}"
        if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == expected:
            print(f"ok (cached) {name}")
            continue
        print(f"fetching {name} ...", flush=True)
        urllib.request.urlretrieve(url, target)
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        if digest != expected:
            target.unlink(missing_ok=True)
            print(f"CHECKSUM MISMATCH for {name}: {digest}", file=sys.stderr)
            return 2
        print(f"ok {name} (sha256 verified)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
