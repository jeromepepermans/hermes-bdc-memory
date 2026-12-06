"""Real E5 inference on a discriminative FR/EN pair.

Skipped unless the pinned snapshot is present: the test never downloads anything.
`BDC_E5_MODEL_DIR` points at it, `scripts/fetch_e5.py` fills it.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from conftest import ROOT

from bdc_memory import dense_e5

MODEL_DIR = Path(os.environ.get("BDC_E5_MODEL_DIR", "")) if os.environ.get("BDC_E5_MODEL_DIR") else None
MANIFEST = ROOT / "models" / "e5-small.json"

pytestmark = [
    pytest.mark.e5,
    pytest.mark.skipif(
        MODEL_DIR is None or not MODEL_DIR.is_dir(),
        reason="pinned E5 snapshot absent (set BDC_E5_MODEL_DIR or run scripts/fetch_e5.py)",
    ),
]


@pytest.fixture(scope="module")
def embedder():
    return dense_e5.load(MODEL_DIR, MANIFEST)


def _cos(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def test_the_manifest_is_mit_and_pins_a_revision():
    manifest = dense_e5.ModelManifest.load(MANIFEST)
    assert manifest.license == "MIT"
    assert len(manifest.revision) == 40
    assert manifest.dimensions == 384
    assert set(manifest.files) == {"model_quantized.onnx", "tokenizer.json"}
    assert all(len(digest) == 64 for digest in manifest.files.values())


def test_checksums_are_enforced(embedder, tmp_path):
    # a corrupted copy must be refused, not silently used
    copy = tmp_path / "model"
    copy.mkdir()
    (copy / "model_quantized.onnx").write_bytes(b"not the model")
    (copy / "tokenizer.json").write_text("{}", encoding="utf-8")
    with pytest.raises(dense_e5.DenseUnavailable, match="sha256"):
        dense_e5.load(copy, MANIFEST)


def test_dense_discriminates_a_paraphrase_from_an_unrelated_text(embedder):
    query = "Comment éviter qu'un lecteur voie un fichier à moitié écrit ?"
    target = (
        "Écrire dans un fichier temporaire puis le renommer garantit qu'aucun lecteur "
        "ne voit un contenu partiel."
    )
    distractor = "Le prix du carburant a augmenté de six centimes au mois de mars."
    q = embedder.embed([query], prefix="query: ")[0]
    t = embedder.embed([target], prefix="passage: ")[0]
    d = embedder.embed([distractor], prefix="passage: ")[0]
    assert len(q) == dense_e5.DIMENSIONS
    assert _cos(q, t) > _cos(q, d) + 0.05, "the paraphrase must win over an unrelated passage"


def test_the_same_question_in_english_lands_near_the_french_answer(embedder):
    french = (
        "Écrire dans un fichier temporaire puis le renommer garantit qu'aucun lecteur "
        "ne voit un contenu partiel."
    )
    english = "How do I stop a reader from seeing a file that is only half written?"
    fr = embedder.embed([french], prefix="passage: ")[0]
    en = embedder.embed([english], prefix="query: ")[0]
    assert _cos(en, fr) > 0.75, "multilingual transfer is the reason this model was chosen"
