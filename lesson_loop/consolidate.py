"""Housekeeping: merge near-duplicate lessons and retire advice that stopped working.

Nothing is deleted. A merged or retired lesson keeps its file in archive/, with
a reason and the id of the lesson that replaced it. `plan_retirements` only
proposes; `apply_proposals` carries them out, so a caller can preview first.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .store import Lesson, Store
from .textutil import jaccard, negations

MERGED_PREFIX = "merged into "
CONTRA_PREFIX = "contradicted by "
FAIL_PREFIX = "failing: "
MAX_KEYWORDS = 40


@dataclass(frozen=True)
class ConsolidateConfig:
    merge_threshold: float = 0.8    # rule token-set similarity needed to merge
    min_uses: int = 4               # a lesson is not judged on its success rate before this
    retire_below: float = 0.4       # retire when the recent win rate falls under this
    window: int = 6                 # how many recent outcomes the win rate looks at
    contradict_losses: int = 2      # trailing losses before a newer rival can retire a lesson


@dataclass(frozen=True)
class Proposal:
    lesson_id: str
    reason: str
    superseded_by: str = ""


@dataclass
class Report:
    merged: List[Tuple[str, str]] = field(default_factory=list)   # (duplicate id, keeper id)
    retired: List[Proposal] = field(default_factory=list)


def window_rate(lesson: Lesson) -> Optional[float]:
    """Share of wins in the recent-outcome string, or None if there is no history."""
    if not lesson.recent:
        return None
    return lesson.recent.count("W") / len(lesson.recent)


def failing(lesson: Lesson, cfg: ConsolidateConfig) -> bool:
    """True once the lesson has the minimum uses and its recent win rate is under the threshold."""
    rate = window_rate(lesson)
    return rate is not None and lesson.uses >= cfg.min_uses and rate < cfg.retire_below


def mergeable(a: Lesson, b: Lesson, cfg: ConsolidateConfig) -> bool:
    """Same trigger and family, same negation words, and rules similar enough."""
    return (
        a.trigger == b.trigger
        and a.family == b.family
        and negations(a.rule) == negations(b.rule)
        and jaccard(a.rule, b.rule) >= cfg.merge_threshold
    )


def _absorb(keeper: Lesson, dup: Lesson, window: int) -> None:
    """Add the duplicate's counts and keywords to the keeper.

    The order of events across two lessons is not recorded, so the keeper's
    outcomes are treated as the latest when the recent strings are joined.
    """
    keeper.uses += dup.uses
    keeper.wins += dup.wins
    keeper.losses += dup.losses
    keeper.recent = (dup.recent + keeper.recent)[-window:]
    for word in dup.keywords:
        if word not in keeper.keywords and len(keeper.keywords) < MAX_KEYWORDS:
            keeper.keywords.append(word)


def merge_duplicates(store: Store, cfg: Optional[ConsolidateConfig] = None) -> List[Tuple[str, str]]:
    """Merge near-duplicate active lessons into the oldest one. Returns (duplicate, keeper) pairs."""
    cfg = cfg or ConsolidateConfig()
    ordered = sorted(store.active(), key=lambda l: (l.created, l.id))
    keepers: List[Lesson] = []
    touched: Dict[str, Lesson] = {}
    dups: List[Lesson] = []
    merged: List[Tuple[str, str]] = []
    for lesson in ordered:
        keeper = next((k for k in keepers if mergeable(k, lesson, cfg)), None)
        if keeper is None:
            keepers.append(lesson)
            continue
        _absorb(keeper, lesson, cfg.window)
        lesson.retire(MERGED_PREFIX + keeper.id, keeper.id)
        touched[keeper.id] = keeper
        dups.append(lesson)
        merged.append((lesson.id, keeper.id))
    for lesson_id in sorted(touched):
        store.save(touched[lesson_id])
    for lesson in dups:
        store.save(lesson)
    return merged


def plan_retirements(store: Store, cfg: Optional[ConsolidateConfig] = None) -> List[Proposal]:
    """Propose retirements without changing anything.

    Rule 1: a lesson with recent trailing losses is contradicted by a newer,
    healthy lesson on the same trigger whose rule differs. Rule 2: it has the
    minimum uses and its recent win rate is under the threshold.
    """
    cfg = cfg or ConsolidateConfig()
    active = sorted(store.active(), key=lambda l: (l.created, l.id))
    plan: Dict[str, Proposal] = {}
    for old in active:
        if old.trigger and old.trailing_losses() >= cfg.contradict_losses:
            rivals = [
                n for n in active
                if n.id != old.id
                and n.trigger == old.trigger
                and n.family == old.family
                and n.created > old.created
                and not mergeable(old, n, cfg)
                and n.trailing_losses() < cfg.contradict_losses
            ]
            if rivals:
                newest = max(rivals, key=lambda n: (n.created, n.id))
                plan[old.id] = Proposal(old.id, CONTRA_PREFIX + newest.id, newest.id)
                continue
        if failing(old, cfg):
            wins = old.recent.count("W")
            reason = f"{FAIL_PREFIX}{wins} of the last {len(old.recent)} uses passed, below {cfg.retire_below:.2f}"
            plan[old.id] = Proposal(old.id, reason, "")
    return [plan[i] for i in sorted(plan)]


def apply_proposals(store: Store, proposals: List[Proposal]) -> None:
    """Retire each proposed lesson (status, reason, replacement link). Files move to archive/."""
    for prop in proposals:
        lesson = store.get(prop.lesson_id)
        if lesson is None:
            continue
        lesson.retire(prop.reason, prop.superseded_by)
        store.save(lesson)


def consolidate_store(store: Store, cfg: Optional[ConsolidateConfig] = None) -> Report:
    """One full pass: merge duplicates, retire stale lessons, rebuild INDEX.md."""
    cfg = cfg or ConsolidateConfig()
    merged = merge_duplicates(store, cfg)
    proposals = plan_retirements(store, cfg)
    apply_proposals(store, proposals)
    store.rebuild_index()
    return Report(merged, proposals)
