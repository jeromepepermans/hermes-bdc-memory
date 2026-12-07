"""E5 small multilingual, ONNX, local and pinned — the dense half of retrieval.

The model is not downloaded at runtime and no network call is ever made by this
module: the files must be present in a directory and match the checksums pinned in
``models/e5-small.json``. Missing files raise ``DenseUnavailable`` with the exact
command to fetch them, and the caller must degrade loudly — never silently.

Two conventions of E5 are part of the contract, not an optimisation:
``prefix="query: "`` for questions and ``"passage: "`` for chunks. Forgetting them
costs several points of retrieval quality without any error.

Pooling is mean-pooling over the attention mask, then L2 normalisation, so cosine
distance in Qdrant is a dot product.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MODEL_FILE = "model_quantized.onnx"
TOKENIZER_FILE = "tokenizer.json"
DIMENSIONS = 384


class DenseUnavailable(RuntimeError):
    """The pinned model files are absent or do not match the manifest."""


@dataclass(frozen=True)
class ModelManifest:
    repository: str
    revision: str
    license: str
    base_model: str
    base_revision: str
    dimensions: int
    files: dict[str, str]
    remote: dict[str, str]

    @classmethod
    def load(cls, path: Path) -> ModelManifest:
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            repository=data["repository"],
            revision=data["revision"],
            license=data["license"],
            base_model=data["base_model"],
            base_revision=data["base_revision"],
            dimensions=int(data["dimensions"]),
            files=dict(data["files"]),
            remote=dict(data.get("remote") or {name: name for name in data["files"]}),
        )


def verify(model_dir: Path, manifest: ModelManifest) -> None:
    """Refuse to run on files that are not the pinned ones."""
    import hashlib

    missing = [name for name in manifest.files if not (model_dir / name).is_file()]
    if missing:
        raise DenseUnavailable(
            f"missing {', '.join(missing)} in {model_dir}; fetch them with "
            f"python3 scripts/fetch_e5.py --into {model_dir}"
        )
    for name, expected in manifest.files.items():
        digest = hashlib.sha256((model_dir / name).read_bytes()).hexdigest()
        if digest != expected:
            raise DenseUnavailable(f"{name}: sha256 does not match the pinned manifest")


class E5Embedder:
    """Minimal ONNX wrapper: no torch, no transformers, no download."""

    def __init__(self, model_dir: Path, manifest: ModelManifest) -> None:
        verify(model_dir, manifest)
        try:
            import numpy as np
            import onnxruntime as ort
            from tokenizers import Tokenizer
        except ImportError as exc:  # pragma: no cover - exercised only without extras
            raise DenseUnavailable(
                "install the dense extra: pip install 'hermes-bdc-memory[e5]'"
            ) from exc
        self._np = np
        self._tokenizer = Tokenizer.from_file(str(model_dir / TOKENIZER_FILE))
        self._tokenizer.enable_truncation(max_length=512)
        self._tokenizer.enable_padding(pad_id=1, pad_token="<pad>")
        self._session = ort.InferenceSession(
            str(model_dir / MODEL_FILE), providers=["CPUExecutionProvider"]
        )
        self._inputs = [item.name for item in self._session.get_inputs()]
        self.name = f"e5-small/{manifest.revision[:8]}"

    def embed(self, texts: list[str], *, prefix: str = "query: ") -> list[list[float]]:
        np = self._np
        encodings = self._tokenizer.encode_batch([prefix + text for text in texts])
        ids = np.array([enc.ids for enc in encodings], dtype=np.int64)
        mask = np.array([enc.attention_mask for enc in encodings], dtype=np.int64)
        feeds: dict[str, Any] = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in self._inputs:
            feeds["token_type_ids"] = np.zeros_like(ids)
        hidden = self._session.run(None, feeds)[0]
        weights = mask[..., None].astype(np.float32)
        pooled = (hidden * weights).sum(1) / np.clip(weights.sum(1), 1e-9, None)
        normalized = pooled / np.linalg.norm(pooled, axis=1, keepdims=True)
        return normalized.astype(float).tolist()


def default_manifest() -> ModelManifest:
    """The manifest ships inside the wheel: an installed copy must work without a checkout."""
    from importlib import resources

    return ModelManifest.load(resources.files("bdc_memory").joinpath("data", "e5-small.json"))


def load(model_dir: Path, manifest: ModelManifest | None = None) -> E5Embedder:
    return E5Embedder(model_dir, manifest or default_manifest())
