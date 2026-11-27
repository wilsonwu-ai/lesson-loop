"""The learning loop: retrieve, attempt, test, distill, update counts, consolidate.

The agent is any callable `agent(task, lessons) -> AgentResult`. A task is any
object with `id`, `family` and `text`. The outcome must come from a test.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Callable, List, Optional, Tuple

from .consolidate import ConsolidateConfig, Report, consolidate_store
from .distill import Attempt, RuleFn, distill_attempt
from .retrieve import RetrieveConfig, retrieve_lessons
from .store import ACTIVE, Lesson, Store, record_use


@dataclass(frozen=True)
class AgentResult:
    """What an agent hands back after one task."""

    outcome: Optional[bool]                    # from a test: True, False, or None if no test ran
    failure_reason: str = ""
    applied: Optional[Tuple[str, ...]] = None  # ids of lessons it acted on; None means all it was shown


Agent = Callable[[Any, List[Lesson]], AgentResult]


@dataclass(frozen=True)
class LoopConfig:
    use_memory: bool = True        # False gives the no-memory arm
    consolidate: bool = True       # False skips merging and retiring
    retrieve: RetrieveConfig = field(default_factory=RetrieveConfig)
    consolidation: ConsolidateConfig = field(default_factory=ConsolidateConfig)


@dataclass(frozen=True)
class TaskRecord:
    task_id: str
    family: str
    day: str
    passed: Optional[bool]
    retrieved: Tuple[str, ...]
    applied: Tuple[str, ...]
    new_lesson: str                # id of the lesson this attempt created, or ""


class Loop:
    """Runs tasks one at a time against a lesson Store."""

    def __init__(self, store: Store, agent: Agent, rule_fn: RuleFn, config: Optional[LoopConfig] = None) -> None:
        self.store = store
        self.agent = agent
        self.rule_fn = rule_fn
        self.config = config or LoopConfig()

    def run_task(self, task: Any, day: date) -> TaskRecord:
        """Retrieve for this task, let the agent try, grade, update counts, write a lesson on failure."""
        cfg = self.config
        shown: List[Lesson] = []
        if cfg.use_memory:
            shown = [h.lesson for h in retrieve_lessons(self.store.active(), task.text, day, cfg.retrieve)]
        result = self.agent(task, shown)
        retrieved = tuple(l.id for l in shown)
        applied = retrieved if result.applied is None else tuple(dict.fromkeys(result.applied))
        passed = result.outcome
        if cfg.use_memory and passed is not None:
            for lesson_id in applied:
                lesson = self.store.get(lesson_id)
                if lesson is not None and lesson.status == ACTIVE:
                    record_use(lesson, passed is True, cfg.consolidation.window)
                    self.store.save(lesson)
        new_id = ""
        if cfg.use_memory:
            attempt = Attempt(task.id, task.family, task.text, passed, result.failure_reason)
            fresh = distill_attempt(attempt, self.rule_fn, day.isoformat())
            if fresh is not None:
                self.store.save(fresh)
                new_id = fresh.id
        return TaskRecord(task.id, task.family, day.isoformat(), passed, retrieved, applied, new_id)

    def end_round(self) -> Optional[Report]:
        """Consolidate if enabled, and rebuild INDEX.md either way."""
        if not self.config.use_memory:
            return None
        if self.config.consolidate:
            return consolidate_store(self.store, self.config.consolidation)
        self.store.rebuild_index()
        return None
