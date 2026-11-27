"""Bench: three arms of a simulated agent, five rounds of 60 tasks, averaged over seeds.

Prints one markdown block. Everything here is a simulation: the "agent" is a
small seeded function, not a language model.
"""
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))  # noqa: E702

import platform
import tempfile
from pathlib import Path
from typing import Dict, List

from lesson_loop.sim import ARM_LABELS, ARMS, SimConfig, run_all


def _rate(passes: int, tasks: int) -> str:
    return f"{passes / tasks:.3f}" if tasks else "n/a"


def render(quick: bool = False) -> str:
    """Run the bench and return the markdown block."""
    seeds = list(range(1, 3 if quick else 9))
    rounds = 3 if quick else 5
    per_round = 24 if quick else 60
    n_seeds = len(seeds)
    runs: List[Dict] = []
    with tempfile.TemporaryDirectory() as tmp:
        for seed in seeds:
            cfg = SimConfig(seed=seed, rounds=rounds, tasks_per_round=per_round)
            results = run_all(cfg, Path(tmp) / f"seed{seed}")
            lessons = results["consolidate"].store.all()
            runs.append({
                "cfg": cfg,
                "results": results,
                "merged": sum(1 for l in lessons if l.retired_reason.startswith("merged into")),
                "stale": sum(1 for l in lessons if l.retired_reason.startswith(("contradicted by", "failing:"))),
            })
    cfg0 = runs[0]["cfg"]

    def pooled(arm: str, r: int, flip: bool = False):
        stats = [run["results"][arm].rounds[r] for run in runs]
        if flip:
            return sum(s.flip_passes for s in stats), sum(s.flip_tasks for s in stats)
        return sum(s.passes for s in stats), sum(s.tasks for s in stats)

    def mean(arm: str, r: int, attr: str) -> float:
        return sum(getattr(run["results"][arm].rounds[r], attr) for run in runs) / n_seeds

    rate = {a: [pooled(a, r)[0] / pooled(a, r)[1] for r in range(rounds)] for a in ARMS}

    out: List[str] = []
    out.append(f"**Simulation, not a live agent.** Mean over {n_seeds} seeds, {rounds} rounds of {per_round} tasks, "
               f"{cfg0.n_families} task families, one family's rule changes at task {cfg0.flip_index}.")
    out.append("")
    head = ["Round"] + [f"Pass rate: {ARM_LABELS[a]}" for a in ARMS] + [f"Active lessons: {ARM_LABELS[a]}" for a in ARMS]
    out.append("| " + " | ".join(head) + " |")
    out.append("|" + "---|" * len(head))
    for r in range(rounds):
        cells = [str(r + 1)] + [f"{rate[a][r]:.3f}" for a in ARMS] + [f"{mean(a, r, 'active_lessons'):.1f}" for a in ARMS]
        out.append("| " + " | ".join(cells) + " |")
    out.append("")
    flip_round = cfg0.flip_index // per_round            # 0-based round that holds the change
    out.append(f"Simulation, only the {cfg0.flip_family} family (the one whose rule changes), pass rate by round:")
    out.append("")
    out.append("| Round | Tasks | " + " | ".join(ARM_LABELS[a] for a in ARMS) + " |")
    out.append("|" + "---|" * (2 + len(ARMS)))
    for r in range(rounds):
        n = pooled("none", r, flip=True)[1]
        marker = " (change)" if r == flip_round else ""
        out.append("| " + " | ".join([f"{r + 1}{marker}", str(n)] + [_rate(*pooled(a, r, flip=True)) for a in ARMS]) + " |")
    out.append("")

    last = rounds - 1
    steps_up = sum(1 for r in range(1, rounds) if rate["consolidate"][r] > rate["consolidate"][r - 1])
    out.append(f"With consolidation the simulated pass rate went from {rate['consolidate'][0]:.3f} in round 1 to "
               f"{rate['consolidate'][last]:.3f} in round {rounds}, against {rate['none'][last]:.3f} in round {rounds} "
               f"with no memory, and it rose in {steps_up} of {rounds - 1} round-to-round steps.")
    written = {a: mean(a, last, "total_lessons") for a in ("memory", "consolidate")}
    out.append(f"After round {rounds} the lesson folder held {mean('consolidate', last, 'active_lessons'):.1f} active lessons "
               f"with consolidation and {mean('memory', last, 'active_lessons'):.1f} without, out of "
               f"{written['consolidate']:.1f} and {written['memory']:.1f} lessons written; retired lessons move to an "
               f"archive folder and are kept.")
    consolidated_flip = pooled("consolidate", last, flip=True)
    plain_flip = pooled("memory", last, flip=True)
    if flip_round >= 1:
        before = _rate(*pooled("consolidate", flip_round - 1, flip=True))
        out.append(f"In the {cfg0.flip_family} family the pass rate with consolidation was {before} in round {flip_round}, "
                   f"before the rule change, and {_rate(*consolidated_flip)} in round {rounds}; without consolidation "
                   f"it was {_rate(*plain_flip)} in round {rounds}.")
    out.append(f"Per run, consolidation merged {sum(r['merged'] for r in runs) / n_seeds:.1f} duplicate lessons and "
               f"retired {sum(r['stale'] for r in runs) / n_seeds:.1f} as contradicted or failing.")
    out.append("")
    out.append(f"Measured with python3 bench/run_bench.py, Python {platform.python_version()}, {platform.machine()}.")
    return "\n".join(out)


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    unknown = [a for a in args if a != "--quick"]
    if unknown:
        print("usage: python3 bench/run_bench.py [--quick]", file=sys.stderr)
        return 2
    print(render(quick="--quick" in args))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
