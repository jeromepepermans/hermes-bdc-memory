"""Deterministic hashing vectoriser ("hashing-v1").

No model download, no API call, no network, no cost: a token is hashed into a
bucket with a sign, terms are weighted by ``1 + log(tf)``, and the vector is L2
normalised so Qdrant's cosine distance is a plain dot product.

What this is: a *lexical* embedding. Two texts that share words score high;
synonyms and paraphrases do not. That is enough to prove the pipeline, the
plumbing and the citation contract end to end, and it keeps the project runnable
on a machine with no GPU and no budget.

What this is not: a replacement for a trained model. Quality numbers measured
with it say nothing about quality with a neural model, and the benchmark says so
explicitly. A real model plugs in at ``embed()`` — same interface, same index
shape — and changing it requires a new collection (the vector size changes).
"""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)
DEFAULT_SIZE = 384


def normalise(text: str) -> str:
    """Case-fold and strip accents so ``flûte`` matches ``flute``."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(char for char in decomposed if not unicodedata.combining(char)).casefold()


def tokenize(text: str) -> list[str]:
    return TOKEN_RE.findall(normalise(text))


@dataclass(frozen=True)
class HashingEmbedder:
    size: int = DEFAULT_SIZE
    name: str = "hashing-v1"

    def embed(self, text: str) -> list[float]:
        vector = [0.0] * self.size
        counts = Counter(tokenize(text))
        if not counts:
            return vector
        for token, count in counts.items():
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
            index = int.from_bytes(digest[:4], "big") % self.size
            sign = 1.0 if digest[4] & 1 else -1.0
            vector[index] += sign * (1.0 + math.log(count))
        norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        return [value / norm for value in vector]


def embedder_for(cfg) -> HashingEmbedder:
    """Embedder matching the configured vector size (0 means "not pinned")."""
    size = cfg.index.vector_size or DEFAULT_SIZE
    return HashingEmbedder(size=size)
