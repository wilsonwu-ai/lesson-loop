"""Shared builders for the tests."""
from __future__ import annotations

from lesson_loop.store import Lesson


def make_lesson(lesson_id: str, rule: str, **kw) -> Lesson:
    """A lesson with sensible defaults; keyword arguments override any field."""
    kw.setdefault("why", "Because a test failed.")
    kw.setdefault("created", "2026-01-01")
    kw.setdefault("source_task", "t0000")
    return Lesson(id=lesson_id, rule=rule, **kw)
