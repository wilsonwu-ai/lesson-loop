"""A seeded task suite and a simulated agent, so the whole loop runs offline.

Eight task families each hide one pitfall. The simulated agent passes a task
only when it was shown an active lesson for that pitfall whose rule is the
currently correct one. Halfway through the run, one family's correct rule
flips, so its old lesson starts causing failures. No model, no network.
"""
from __future__ import annotations

import csv
import random
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .distill import Attempt
from .loop import AgentResult, Loop, LoopConfig, TaskRecord
from .store import Lesson, Store

FAMILIES = ("ledger", "roster", "mailer", "parser", "catalog", "report", "router", "archive")

# One pitfall per family: (key, the rule before the change, the rule after the change).
PITFALLS = (
    ("date_format", "Write every date in ISO form, year then month then day",
     "Write every date day first, then month, then year"),
    ("stable_sort", "Sort with a stable sort so equal keys keep their order",
     "Sort by key and then break ties by the record id"),
    ("strip_spaces", "Strip spaces from both sides before comparing text",
     "Compare text exactly and keep the spaces as typed"),
    ("utc_time", "Store every timestamp in UTC",
     "Store every timestamp in the local zone of the user"),
    ("round_money", "Round money to whole cents only at the final step",
     "Round money to whole cents after every step"),
    ("empty_input", "Return an empty list for empty input, never raise",
     "Raise a clear error for empty input, never return a list"),
    ("unicode_names", "Normalize names to NFC before matching",
     "Match names byte for byte without any normalizing"),
    ("retry_limit", "Retry a failed call at most three times",
     "Retry a failed call until it succeeds or time runs out"),
)
FLAKY_REASON = "flaky: Retry once when a test times out"

ARMS = ("none", "memory", "consolidate")
ARM_LABELS = {
    "none": "no memory",
    "memory": "memory, no consolidation",
    "consolidate": "memory + consolidation",
}


@dataclass(frozen=True)
class SimConfig:
    seed: int = 7
    rounds: int = 5
    tasks_per_round: int = 60
    n_families: int = 8
    vocab_size: int = 24          # words per family vocabulary
    family_words: int = 3         # family words in each task text
    generic_pool: int = 40        # shared words that act as distractors
    generic_words: int = 1
    noise: float = 0.04           # chance a correct lesson still fails the test
    luck: float = 0.05            # chance of passing with no usable lesson
    flip_family: str = "ledger"
    flip_at: Optional[int] = None  # task index of the rule change; None means halfway
    start: date = date(2026, 1, 1)

    def __post_init__(self) -> None:
        if not 1 <= self.n_families <= len(FAMILIES):
            raise ValueError("n_families must be between 1 and 8")
        if self.flip_family not in FAMILIES[: self.n_families]:
            raise ValueError("flip_family must be one of the families in use")
        if self.rounds < 1 or self.tasks_per_round < 1:
            raise ValueError("rounds and tasks_per_round must be at least 1")
        if self.family_words > self.vocab_size or self.generic_words > self.generic_pool:
            raise ValueError("cannot sample more words than the pool holds")

    @property
    def total_tasks(self) -> int:
        return self.rounds * self.tasks_per_round

    @property
    def flip_index(self) -> int:
        return self.total_tasks // 2 if self.flip_at is None else self.flip_at

    def day(self, index: int) -> date:
        """One task per simulated day."""
        return self.start + timedelta(days=index)


@dataclass(frozen=True)
class SimTask:
    id: str
    index: int
    family: str
    text: str


def pitfall_of(family: str) -> Tuple[str, str, str]:
    return PITFALLS[FAMILIES.index(family)]


def expected_rule(cfg: SimConfig, family: str, index: int) -> str:
    """The rule a lesson must state to be correct for this task."""
    _, before, after = pitfall_of(family)
    flipped = family == cfg.flip_family and index >= cfg.flip_index
    return after if flipped else before


def make_tasks(cfg: SimConfig) -> List[SimTask]:
    """The task list. It depends only on the seed, so every arm sees the same tasks."""
    rng = random.Random(f"tasks:{cfg.seed}")
    families = FAMILIES[: cfg.n_families]
    tasks: List[SimTask] = []
    for index in range(cfg.total_tasks):
        family = rng.choice(families)
        words = [f"{family}{n:02d}" for n in rng.sample(range(cfg.vocab_size), cfg.family_words)]
        words += [f"misc{n:02d}" for n in rng.sample(range(cfg.generic_pool), cfg.generic_words)]
        tasks.append(SimTask(f"t{index:04d}", index, family, " ".join(words)))
    return tasks


def sim_rule_fn(attempt: Attempt) -> Tuple[str, str]:
    """The simulation's rule writer: the test's failure message already names the rule."""
    _, _, expected = attempt.failure_reason.partition(":")
    return expected.strip(), "A test failed on a task of this kind when the rule was not followed."


def make_agent(cfg: SimConfig):
    """Build the simulated agent. Its luck and noise draws depend on the seed and task id only."""

    def agent(task: SimTask, lessons: List[Lesson]) -> AgentResult:
        key = pitfall_of(task.family)[0]
        expected = expected_rule(cfg, task.family, task.index)
        rng = random.Random(f"agent:{cfg.seed}:{task.id}")
        luck, flake = rng.random(), rng.random()
        followed = next((l for l in lessons if l.trigger == key), None)
        if followed is None:
            if luck < cfg.luck:
                return AgentResult(True, "", ())
            return AgentResult(False, f"{key}: {expected}", ())
        if followed.rule == expected:
            if flake < cfg.noise:
                return AgentResult(False, FLAKY_REASON, (followed.id,))
            return AgentResult(True, "", (followed.id,))
        return AgentResult(False, f"{key}: {expected}", (followed.id,))

    return agent


@dataclass(frozen=True)
class RoundStat:
    round: int            # 1-based
    tasks: int
    passes: int
    flip_tasks: int       # tasks from the family whose rule changes
    flip_passes: int
    active_lessons: int
    total_lessons: int    # active plus archived

    @property
    def pass_rate(self) -> float:
        return self.passes / self.tasks

    @property
    def flip_rate(self) -> Optional[float]:
        return self.flip_passes / self.flip_tasks if self.flip_tasks else None


@dataclass
class ArmResult:
    arm: str
    rounds: List[RoundStat]
    records: List[TaskRecord]
    store: Store


def run_arm(cfg: SimConfig, arm: str, workdir: Path) -> ArmResult:
    """Run every round for one arm, keeping its lesson folder under workdir/<arm>."""
    if arm not in ARMS:
        raise ValueError(f"unknown arm: {arm!r}")
    store = Store(Path(workdir) / arm)
    loop = Loop(
        store, make_agent(cfg), sim_rule_fn,
        LoopConfig(use_memory=arm != "none", consolidate=arm == "consolidate"),
    )
    tasks = make_tasks(cfg)
    stats: List[RoundStat] = []
    records: List[TaskRecord] = []
    for r in range(cfg.rounds):
        chunk = tasks[r * cfg.tasks_per_round:(r + 1) * cfg.tasks_per_round]
        recs = [loop.run_task(t, cfg.day(t.index)) for t in chunk]
        loop.end_round()
        records.extend(recs)
        flip = [rec for rec in recs if rec.family == cfg.flip_family]
        stats.append(RoundStat(
            round=r + 1,
            tasks=len(recs),
            passes=sum(1 for rec in recs if rec.passed is True),
            flip_tasks=len(flip),
            flip_passes=sum(1 for rec in flip if rec.passed is True),
            active_lessons=len(store.active()),
            total_lessons=len(store.all()),
        ))
    return ArmResult(arm, stats, records, store)


def run_all(cfg: SimConfig, base: Path) -> Dict[str, ArmResult]:
    """Run the three arms on the same tasks."""
    return {arm: run_arm(cfg, arm, Path(base)) for arm in ARMS}


def write_csv(results: Dict[str, ArmResult], path: Path) -> None:
    """One row per arm and round, for later analysis."""
    columns = ["arm", "round", "tasks", "passes", "pass_rate", "flip_tasks", "flip_passes",
               "active_lessons", "total_lessons"]
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(columns)
        for arm in ARMS:
            if arm not in results:
                continue
            for s in results[arm].rounds:
                writer.writerow([arm, s.round, s.tasks, s.passes, f"{s.pass_rate:.4f}",
                                 s.flip_tasks, s.flip_passes, s.active_lessons, s.total_lessons])


def format_table(results: Dict[str, ArmResult]) -> str:
    """Markdown table for one seed: pass rate and active lessons per arm and round."""
    arms = [a for a in ARMS if a in results]
    head = ["Round"] + [f"Pass rate: {ARM_LABELS[a]}" for a in arms] + [f"Active lessons: {ARM_LABELS[a]}" for a in arms]
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for i in range(len(results[arms[0]].rounds)):
        cells = [str(i + 1)]
        cells += [f"{results[a].rounds[i].pass_rate:.3f}" for a in arms]
        cells += [str(results[a].rounds[i].active_lessons) for a in arms]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)
