"""Tiny text helpers shared by the modules: tokens, keywords, similarity."""
from __future__ import annotations

import re
from typing import FrozenSet, List

STOPWORDS = frozenset(
    "a an and are as at be by for from in is it of on or so the then to was with when that this".split()
)
NEGATIONS = frozenset({"not", "never", "avoid", "no", "don", "without"})

_TOKEN = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> List[str]:
    """Lowercase the text and split it into runs of letters and digits."""
    return _TOKEN.findall(text.lower())


def keywords_from(text: str, limit: int = 8) -> List[str]:
    """First `limit` distinct tokens of 3+ characters that are not stopwords, in text order."""
    found: List[str] = []
    for tok in tokenize(text):
        if len(tok) >= 3 and tok not in STOPWORDS and tok not in found:
            found.append(tok)
            if len(found) >= limit:
                break
    return found


def jaccard(a: str, b: str) -> float:
    """Token-set similarity: size of the overlap divided by size of the union."""
    sa, sb = set(tokenize(a)), set(tokenize(b))
    if not sa and not sb:
        return 1.0
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def negations(text: str) -> FrozenSet[str]:
    """The negation words (not, never, avoid...) that appear in the text."""
    return frozenset(set(tokenize(text)) & NEGATIONS)
