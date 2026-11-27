"""Command line: sim, show, query, add, retire, consolidate."""
from __future__ import annotations

import argparse
import sys
import tempfile
from datetime import date
from pathlib import Path
from typing import List, Optional

from . import __version__
from .consolidate import ConsolidateConfig, apply_proposals, consolidate_store, plan_retirements
from .distill import trigger_of
from .retrieve import retrieve_lessons
from .sim import SimConfig, format_table, run_all, write_csv
from .store import Lesson, Store, make_id
from .textutil import keywords_from


def _iso_date(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not an ISO date (YYYY-MM-DD): {text!r}")


def _existing_store(path: str) -> Optional[Store]:
    if not Path(path).is_dir():
        print("error: lesson folder not found", file=sys.stderr)
        return None
    return Store(path)


def cmd_sim(args: argparse.Namespace) -> int:
    cfg = SimConfig(seed=args.seed, rounds=args.rounds, tasks_per_round=args.tasks)
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(args.keep) if args.keep else Path(tmp)
        results = run_all(cfg, base)
        print(f"Simulation, seed {cfg.seed}: {cfg.rounds} rounds of {cfg.tasks_per_round} tasks, "
              f"rule change at task {cfg.flip_index} in the {cfg.flip_family} family.")
        print()
        print(format_table(results))
        if args.csv:
            write_csv(results, Path(args.csv))
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    store = _existing_store(args.dir)
    if store is None:
        return 2
    lessons = store.all()
    active = [l for l in lessons if l.status == "active"]
    retired = [l for l in lessons if l.status != "active"]
    print(f"{len(active)} active, {len(retired)} retired")
    for l in active:
        print(f"  {l.id}  won {l.wins} of {l.uses}  [{l.family or '-'}]  {l.rule}")
    for l in retired:
        print(f"  {l.id}  retired ({l.retired_reason})  {l.rule}")
    return 0


def cmd_query(args: argparse.Namespace) -> int:
    store = _existing_store(args.dir)
    if store is None:
        return 2
    now = args.today or date.today()
    hits = retrieve_lessons(store.active(), args.text, now, family=args.family, k=args.k)
    if not hits:
        print("no matching lessons")
        return 0
    for h in hits:
        print(f"{h.score:.3f}  {h.lesson.id}  {h.lesson.rule}")
    return 0


def cmd_add(args: argparse.Namespace) -> int:
    store = Store(args.dir)
    rule = " ".join(args.rule.split())
    trigger = args.trigger or trigger_of(rule)
    lesson_id = make_id(args.source_task, trigger, rule)
    if store.get(lesson_id) is not None:
        print(f"already exists: {lesson_id}")
        return 0
    words = [w.strip().lower() for w in args.keywords.split(",") if w.strip()] if args.keywords else keywords_from(rule)
    store.save(Lesson(
        id=lesson_id, rule=rule, why=" ".join(args.why.split()),
        created=(args.today or date.today()).isoformat(), source_task=args.source_task,
        family=args.family, trigger=trigger, keywords=words,
    ))
    store.rebuild_index()
    print(f"added {lesson_id}")
    return 0


def _config(args: argparse.Namespace) -> ConsolidateConfig:
    return ConsolidateConfig(min_uses=args.min_uses, retire_below=args.below)


def cmd_retire(args: argparse.Namespace) -> int:
    store = _existing_store(args.dir)
    if store is None:
        return 2
    proposals = plan_retirements(store, _config(args))
    if not proposals:
        print("no retirements proposed")
        return 0
    verb = "would retire" if args.dry_run else "retired"
    for p in proposals:
        print(f"{verb}  {p.lesson_id}  {p.reason}")
    if args.dry_run:
        print("dry run: nothing was changed")
    else:
        apply_proposals(store, proposals)
        store.rebuild_index()
    return 0


def cmd_consolidate(args: argparse.Namespace) -> int:
    store = _existing_store(args.dir)
    if store is None:
        return 2
    report = consolidate_store(store, _config(args))
    for dup, keeper in report.merged:
        print(f"merged  {dup} into {keeper}")
    for p in report.retired:
        print(f"retired  {p.lesson_id}  {p.reason}")
    print(f"{len(report.merged)} merged, {len(report.retired)} retired")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lesson-loop",
        description="A lesson memory for agents: one lesson per failure, a few retrieved per task, stale advice retired.",
    )
    parser.add_argument("--version", action="version", version=f"lesson-loop {__version__}")
    sub = parser.add_subparsers(dest="command", required=True, metavar="command")

    p = sub.add_parser("sim", help="run the seeded simulation and print a per-round table")
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--rounds", type=int, default=5)
    p.add_argument("--tasks", type=int, default=60, help="tasks per round")
    p.add_argument("--csv", help="also write per-round numbers to this CSV file")
    p.add_argument("--keep", help="keep the lesson folders of the three arms under this folder")
    p.set_defaults(func=cmd_sim)

    p = sub.add_parser("show", help="list the lessons in a folder")
    p.add_argument("dir")
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("query", help="rank lessons for a task description")
    p.add_argument("dir")
    p.add_argument("text")
    p.add_argument("-k", type=int, default=3)
    p.add_argument("--family")
    p.add_argument("--today", type=_iso_date, help="date used for the recency factor (YYYY-MM-DD)")
    p.set_defaults(func=cmd_query)

    p = sub.add_parser("add", help="write a lesson by hand")
    p.add_argument("dir")
    p.add_argument("--rule", required=True)
    p.add_argument("--why", required=True)
    p.add_argument("--keywords", help="comma separated; default is taken from the rule")
    p.add_argument("--family", default="")
    p.add_argument("--trigger", help="short key for the situation; default is taken from the rule")
    p.add_argument("--source-task", default="manual")
    p.add_argument("--today", type=_iso_date)
    p.set_defaults(func=cmd_add)

    for name, func, text in (
        ("retire", cmd_retire, "retire lessons that stopped working (use --dry-run to preview)"),
        ("consolidate", cmd_consolidate, "merge duplicates, then retire stale lessons"),
    ):
        p = sub.add_parser(name, help=text)
        p.add_argument("dir")
        p.add_argument("--min-uses", type=int, default=4)
        p.add_argument("--below", type=float, default=0.4, help="retire under this recent win rate")
        if name == "retire":
            p.add_argument("--dry-run", action="store_true", help="show what would change and change nothing")
        p.set_defaults(func=func)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args))
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
