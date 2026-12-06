"""Exact-reference lookup: identifiers, not semantics.

A question like "what happened in C1159" must not be answered by a paraphrase
that merely sounds similar. This module only matches literal references: an
identifier present in a note id or in the text, case-sensitive at the token level.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Identifiers worth an exact lookup: C1159, error:152, TICKET-42, v1.2.3, note-001.
IDENTIFIER = re.compile(r"\b(?:[A-Z]{1,4}[-_]?\d{2,6}|[A-Za-z_]+:\d+|v\d+\.\d+(?:\.\d+)?)\b")


@dataclass(frozen=True)
class ExactHit:
    key: str
    term: str
    where: str  # "id" or "body"


def identifiers(query: str) -> list[str]:
    return list(dict.fromkeys(IDENTIFIER.findall(query)))


def find(query: str, documents: list[tuple[str, str]]) -> list[ExactHit]:
    """Documents that literally contain a reference found in the query."""
    terms = identifiers(query)
    if not terms:
        return []
    hits: list[ExactHit] = []
    for key, text in documents:
        for term in terms:
            if term == key or term in key:
                hits.append(ExactHit(key=key, term=term, where="id"))
                break
            if term in text:
                hits.append(ExactHit(key=key, term=term, where="body"))
                break
    return hits
