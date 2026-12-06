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

# Function words carry no evidence. They must not score, otherwise "quel est le taux
# de cotisation..." matches every note through "le", "de", "un" and abstention dies.
STOPWORDS = frozenset(
    """
    a an the and or of in on at to for with from by is are was were be been
    de la le les des du un une et ou en dans sur pour par avec sans au aux ce
    cette ces quel quelle quels quelles est sont ete a ai as ont
    der die das den dem des ein eine einer eines und oder ist sind im in mit
    von zu fur auf aus bei nach
    el los las del y o es son en con por para de un una
    il lo gli della delle dei degli e o sono in con per su di un una da nel nella
    what which how why when where who does do did can could should would
    combien comment pourquoi quand ou qui que quoi faire
    """.split()
)


# French elisions left behind by tokenisation: "qu'on" -> "qu", "l'écriture" -> "l".
ELISIONS = frozenset({"qu", "l", "d", "s", "n", "j", "m", "t", "c", "y", "on", "ne", "pas", "lit"})


def content_tokens(text: str) -> list[str]:
    """Tokens that carry evidence: no function words, no one-letter elisions.

    ``d'un`` and ``l'écriture`` leave a stray ``d``/``l`` behind; a single letter is
    never evidence, and letting it score makes an unrelated question match a note.
    """
    return [
        token
        for token in tokenize(text)
        if len(token) > 1 and token not in STOPWORDS and token not in ELISIONS
    ]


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
