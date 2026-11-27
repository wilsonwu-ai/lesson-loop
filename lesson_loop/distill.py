"""Write path: turn a graded attempt into a candidate lesson.

Only a failed test creates a lesson. An attempt with no test outcome is ignored,
and a model's opinion of its own work never counts as an outcome.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional, Tuple

from .store import Lesson, make_id
from .textutil import keywords_from, tokenize


@dataclass(frozen=True)
class Attempt:
    """One graded try at one task."""

    task_id: str
    family: str
    text: str
    outcome: Optional[bool]      # True passed, False failed, None means no test ran
    failure_reason: str = ""


RuleFn = Callable[[Attempt], Tuple[str, str]]


def default_rule_fn(attempt: Attempt) -> Tuple[str, str]:
    """Rule = the part of the failure reason after the first colon (or all of it)."""
    head, sep, tail = attempt.failure_reason.partition(":")
    rule = tail.strip() if sep else head.strip()
    return rule, "A test failed on a task of this kind without this rule."


def trigger_of(reason: str) -> str:
    """Short key for what went wrong: the words before the first colon, joined by underscores."""
    head = reason.split(":", 1)[0]
    return "_".join(tokenize(head))[:40]


def distill_attempt(attempt: Attempt, rule_fn: RuleFn, created: str) -> Optional[Lesson]:
    """Return a new lesson for a failed, graded attempt; otherwise None.

    `rule_fn(attempt)` returns (rule, why). It is only called for a real failure.
    """
    if attempt.outcome is not False:
        return None
    if not attempt.failure_reason.strip():
        return None
    rule, why = rule_fn(attempt)
    rule = " ".join(str(rule).split())
    why = " ".join(str(why).split())
    if not rule:
        return None
    trigger = trigger_of(attempt.failure_reason)
    return Lesson(
        id=make_id(attempt.task_id, trigger, rule),
        rule=rule,
        why=why,
        created=created,
        source_task=attempt.task_id,
        family=attempt.family,
        trigger=trigger,
        keywords=keywords_from(attempt.text),
    )
