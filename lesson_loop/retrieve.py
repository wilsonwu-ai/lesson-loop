"""Read path: rank active lessons for the next task.

score = BM25(query, rule + why + keywords) x recency x smoothed success rate.
No model, no embeddings: the ranking is plain arithmetic.
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from datetime import date
from typing import List, Optional, Sequence

from .store import ACTIVE, Lesson
from .textutil import tokenize


@dataclass(frozen=True)
class RetrieveConfig:
    k: int = 3                      # lessons returned
    k1: float = 1.5                 # BM25 term saturation
    b: float = 0.75                 # BM25 length normalisation
    half_life_days: float = 90.0    # age at which the recency bonus halves
    recency_floor: float = 0.5      # recency never drops below this
    prior_wins: float = 1.0         # smoothing: a lesson starts at an even 50 percent
    prior_losses: float = 1.0


@dataclass(frozen=True)
class Hit:
    lesson: Lesson
    score: float
    bm25: float
    recency: float
    success: float


def bm25_scores(docs: Sequence[Sequence[str]], query: Sequence[str], k1: float = 1.5, b: float = 0.75) -> List[float]:
    """Okapi BM25 score of each tokenised document for the query tokens."""
    n = len(docs)
    if n == 0:
        return []
    avgdl = (sum(len(d) for d in docs) / n) or 1.0
    tfs = [Counter(d) for d in docs]
    scores = [0.0] * n
    for term in sorted(set(query)):
        df = sum(1 for tf in tfs if term in tf)
        if df == 0:
            continue
        idf = math.log(1.0 + (n - df + 0.5) / (df + 0.5))
        for i, tf in enumerate(tfs):
            freq = tf.get(term, 0)
            if freq:
                norm = freq + k1 * (1.0 - b + b * len(docs[i]) / avgdl)
                scores[i] += idf * freq * (k1 + 1.0) / norm
    return scores


def recency_factor(created: str, now: date, cfg: RetrieveConfig) -> float:
    """1.0 for a lesson written today, easing down to `recency_floor` as it ages."""
    try:
        made = date.fromisoformat(created)
    except ValueError:
        return 1.0
    age = max(0, (now - made).days)
    return cfg.recency_floor + (1.0 - cfg.recency_floor) * 0.5 ** (age / cfg.half_life_days)


def success_rate(lesson: Lesson, cfg: RetrieveConfig) -> float:
    """Smoothed win rate: (wins + prior) / (uses + both priors)."""
    return (lesson.wins + cfg.prior_wins) / (lesson.uses + cfg.prior_wins + cfg.prior_losses)


def retrieve_lessons(
    lessons: Sequence[Lesson],
    query: str,
    now: date,
    cfg: Optional[RetrieveConfig] = None,
    family: Optional[str] = None,
    k: Optional[int] = None,
) -> List[Hit]:
    """Top-k active lessons for the query, best first. Lessons with no word in common are skipped."""
    cfg = cfg or RetrieveConfig()
    pool = [l for l in lessons if l.status == ACTIVE and (family is None or l.family == family)]
    if not pool:
        return []
    docs = [tokenize(" ".join([l.rule, l.why, " ".join(l.keywords)])) for l in pool]
    scores = bm25_scores(docs, tokenize(query), cfg.k1, cfg.b)
    hits: List[Hit] = []
    for lesson, base in zip(pool, scores):
        if base <= 0.0:
            continue
        rec = recency_factor(lesson.created, now, cfg)
        suc = success_rate(lesson, cfg)
        hits.append(Hit(lesson, base * rec * suc, base, rec, suc))
    hits.sort(key=lambda h: (-h.score, h.lesson.id))
    return hits[: (cfg.k if k is None else k)]
