"""BM25 over the same tokenisation as the rest of the project.

Pure Python, no dependency, deterministic. It is the sparse half of hybrid
retrieval: a term that appears in one note out of a thousand weighs much more than
one that appears everywhere, and a long note does not win just by being long.

The identifier is the note id and the chunk index, exactly like the vector index,
so a lexical hit and a dense hit can be merged without a lookup table.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field

from bdc_memory.embedding import content_tokens


@dataclass
class Document:
    key: str
    tokens: list[str] = field(default_factory=list)
    length: int = 0


@dataclass(frozen=True)
class BM25:
    """Okapi BM25 with the classic parameters; k1=1.5, b=0.75."""

    k1: float = 1.5
    b: float = 0.75

    def index(self, documents: list[tuple[str, str]]) -> BM25Index:
        docs = [Document(key=key, tokens=content_tokens(text)) for key, text in documents]
        for doc in docs:
            doc.length = len(doc.tokens)
        total = sum(doc.length for doc in docs)
        return BM25Index(self, docs, total / len(docs) if docs else 0.0)


@dataclass(frozen=True)
class BM25Index:
    params: BM25
    documents: list[Document]
    average_length: float

    def _idf(self, term: str) -> float:
        containing = sum(1 for doc in self.documents if term in doc.tokens)
        if containing == 0:
            return 0.0
        n = len(self.documents)
        return math.log(1.0 + (n - containing + 0.5) / (containing + 0.5))

    def scores(self, query: str) -> dict[str, float]:
        """Score every document against the query terms; absent terms score 0."""
        terms = list(dict.fromkeys(content_tokens(query)))
        if not terms or not self.documents:
            return {}
        idf = {term: self._idf(term) for term in terms}
        results: dict[str, float] = {}
        for doc in self.documents:
            counts = Counter(doc.tokens)
            total = 0.0
            for term in terms:
                frequency = counts.get(term, 0)
                if not frequency:
                    continue
                norm = 1.0 - self.params.b + self.params.b * (doc.length / (self.average_length or 1.0))
                total += idf[term] * (frequency * (self.params.k1 + 1)) / (
                    frequency + self.params.k1 * norm
                )
            if total > 0:
                results[doc.key] = total
        return results

    def search(self, query: str, limit: int = 10) -> list[tuple[str, float]]:
        scored = self.scores(query)
        return sorted(scored.items(), key=lambda item: (-item[1], item[0]))[:limit]


def explain(query: str, index: BM25Index, key: str) -> dict[str, float]:
    """Per-term contribution for one document: the diagnostic behind a score."""
    counts = Counter(next((doc.tokens for doc in index.documents if doc.key == key), []))
    out: dict[str, float] = {}
    for term in dict.fromkeys(content_tokens(query)):
        frequency = counts.get(term, 0)
        if not frequency:
            continue
        idf = index._idf(term)
        length = next((doc.length for doc in index.documents if doc.key == key), 0)
        norm = 1.0 - index.params.b + index.params.b * (length / (index.average_length or 1.0))
        out[term] = idf * (frequency * (index.params.k1 + 1)) / (frequency + index.params.k1 * norm)
    return out
