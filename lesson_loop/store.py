"""Lesson files on disk: one Markdown file per lesson, plus a rebuildable INDEX.md.

The lesson files are the only source of truth. Active lessons live in the root
folder. Retired lessons move to `archive/` so the folder an agent reads holds
only advice that is still in force, while nothing is ever deleted.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Union

ACTIVE = "active"
RETIRED = "retired"
INDEX_NAME = "INDEX.md"
ARCHIVE_NAME = "archive"
ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
FIELDS = (
    "id", "rule", "why", "created", "source_task", "family", "trigger", "keywords",
    "uses", "wins", "losses", "recent", "status", "retired_reason", "superseded_by",
)


@dataclass
class Lesson:
    """One rule learned from one failure, with its track record."""

    id: str
    rule: str
    why: str = ""
    created: str = ""          # ISO date
    source_task: str = ""      # the task whose failed test produced it
    family: str = ""           # task family, used to scope retrieval
    trigger: str = ""          # short key for the situation the rule is about
    keywords: List[str] = field(default_factory=list)
    uses: int = 0
    wins: int = 0
    losses: int = 0
    recent: str = ""           # last few outcomes, oldest first: W or L
    status: str = ACTIVE
    retired_reason: str = ""
    superseded_by: str = ""

    def retire(self, reason: str, superseded_by: str = "") -> None:
        """Mark the lesson retired, keeping the reason and the replacement id."""
        self.status = RETIRED
        self.retired_reason = reason
        self.superseded_by = superseded_by

    def trailing_losses(self) -> int:
        """How many losses sit at the end of the recent-outcome string."""
        return len(self.recent) - len(self.recent.rstrip("L"))


def make_id(source_task: str, trigger: str, rule: str) -> str:
    """Deterministic id: the same task, trigger and rule always give the same id."""
    digest = hashlib.sha1(f"{source_task}|{trigger}|{rule}".encode("utf-8")).hexdigest()
    return "L" + digest[:10]


def record_use(lesson: Lesson, won: bool, window: int = 6) -> None:
    """Count one use of the lesson and keep the last `window` outcomes."""
    lesson.uses += 1
    if won:
        lesson.wins += 1
    else:
        lesson.losses += 1
    lesson.recent = (lesson.recent + ("W" if won else "L"))[-window:]


def to_text(lesson: Lesson) -> str:
    """Render a lesson as Markdown: JSON-encoded front matter, then a readable body."""
    lines = ["---"]
    for name in FIELDS:
        lines.append(f"{name}: {json.dumps(getattr(lesson, name), ensure_ascii=False)}")
    lines.append("---")
    lines.append("")
    lines.append("# " + " ".join(lesson.rule.split()))
    lines.append("")
    lines.append(" ".join(lesson.why.split()))
    return "\n".join(lines) + "\n"


def from_text(text: str) -> Lesson:
    """Parse the output of `to_text`. Raises ValueError on a malformed file."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError("missing front matter")
    data: Dict[str, object] = {}
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if not line.strip():
            continue
        key, sep, value = line.partition(": ")
        if not sep:
            raise ValueError(f"bad front matter line: {line!r}")
        data[key.strip()] = json.loads(value)
    else:
        raise ValueError("front matter is not closed")
    known = {n: data[n] for n in FIELDS if n in data}
    if "id" not in known or "rule" not in known:
        raise ValueError("front matter needs id and rule")
    for name in ("uses", "wins", "losses"):
        known[name] = int(known.get(name, 0))
    known["keywords"] = [str(w) for w in known.get("keywords", [])]
    if known.get("status", ACTIVE) not in (ACTIVE, RETIRED):
        raise ValueError("status must be active or retired")
    return Lesson(**known)  # type: ignore[arg-type]


def atomic_write(path: Path, text: str) -> None:
    """Write to a temp file in the same folder, then rename over the target."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".part", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class Store:
    """A folder of lesson files. One Store instance should own a folder at a time."""

    def __init__(self, root: Union[str, Path]) -> None:
        self.root = Path(root)
        self._cache: Optional[Dict[str, Lesson]] = None

    @property
    def archive_dir(self) -> Path:
        return self.root / ARCHIVE_NAME

    def path_for(self, lesson: Lesson) -> Path:
        """Active lessons sit in the root folder, retired ones in archive/."""
        folder = self.root if lesson.status == ACTIVE else self.archive_dir
        return folder / f"{lesson.id}.md"

    def _ensure(self) -> Dict[str, Lesson]:
        if self._cache is None:
            found: Dict[str, Lesson] = {}
            for folder in (self.root, self.archive_dir):
                if not folder.is_dir():
                    continue
                for path in sorted(folder.glob("*.md")):
                    if path.name == INDEX_NAME:
                        continue
                    try:
                        lesson = from_text(path.read_text(encoding="utf-8"))
                    except ValueError as exc:
                        raise ValueError(f"{path.name}: {exc}") from exc
                    found[lesson.id] = lesson
            self._cache = found
        return self._cache

    def reload(self) -> None:
        """Forget the in-memory copy so the next read goes back to the files."""
        self._cache = None

    def all(self) -> List[Lesson]:
        """Every lesson, active and retired, sorted by id."""
        cache = self._ensure()
        return [cache[i] for i in sorted(cache)]

    def active(self) -> List[Lesson]:
        """Active lessons only, sorted by id."""
        return [l for l in self.all() if l.status == ACTIVE]

    def get(self, lesson_id: str) -> Optional[Lesson]:
        return self._ensure().get(lesson_id)

    def save(self, lesson: Lesson) -> Path:
        """Write the lesson file atomically; a retired lesson moves into archive/."""
        if not ID_RE.match(lesson.id):
            raise ValueError(f"bad lesson id: {lesson.id!r}")
        if lesson.status not in (ACTIVE, RETIRED):
            raise ValueError("status must be active or retired")
        path = self.path_for(lesson)
        atomic_write(path, to_text(lesson))
        other = (self.archive_dir if lesson.status == ACTIVE else self.root) / f"{lesson.id}.md"
        if other.exists():
            other.unlink()
        self._ensure()[lesson.id] = lesson
        return path

    def index_text(self) -> str:
        """INDEX.md content: one line per active lesson, the rule only."""
        lines = [
            "# Lesson index",
            "",
            "Active lessons only. Built from the lesson files, so it can be deleted and rebuilt.",
            "",
        ]
        active = self.active()
        if not active:
            lines.append("_No active lessons._")
        for lesson in active:
            lines.append(f"- {lesson.id} | {lesson.family or '-'} | {' '.join(lesson.rule.split())}")
        return "\n".join(lines) + "\n"

    def rebuild_index(self) -> Path:
        """Write INDEX.md from the lesson files."""
        path = self.root / INDEX_NAME
        atomic_write(path, self.index_text())
        return path
