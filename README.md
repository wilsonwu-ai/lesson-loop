# lesson-loop

A lesson memory for agents: one lesson per failure, only the few that match the next task, and stale advice retired, with no fine-tuning.

![License: MIT](https://img.shields.io/badge/license-MIT-0A2942) ![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-0A2942) ![dependencies: none](https://img.shields.io/badge/dependencies-none-0A2942)

![Loop diagram: a test grades each attempt, a failed test becomes one lesson file, the next task pulls the best few lessons, and an end-of-round pass merges duplicates and retires lessons that stopped paying off.](docs/diagram.svg)

## S: Situation

Think of a kitchen notebook. Every time a dish burns, you write down what went wrong. Months later some of those tips are out of date, and the notebook is so thick that you stop reading it.

An agent that does similar jobs every day has the same problem. It repeats old mistakes because nothing carries over from one run to the next. The usual fixes both hurt. Pasting every past note into the prompt crowds out the real task. Retraining the model on its own history is slow, costly and hard to undo. And advice that was right last month can turn wrong when a rule changes, so a memory that only ever grows ends up misleading the agent.

## T: Task

The kitchen notebook needs house rules. One page per burnt dish, only when the taste test says it burned. Pull a few pages before cooking, and clear out old pages that stopped helping.

In code terms, this repo must build a small memory that learns from graded results and cleans up after itself.

- One lesson per failure, and only when a test says the attempt failed. A model's own opinion of its work never counts.
- Before each task, hand the agent only the few lessons that fit that task.
- Merge lessons that say the same thing, and retire lessons that stop working.
- Touch no model weights and call no model.
- Run offline with the Python standard library, and give the same output for the same seed, so the claims can be checked by anyone.

Because it needs no network, the bench uses a simulated agent and a seeded task suite. That keeps the numbers repeatable. It also means they describe the mechanism, not a real model.

## A: Action

Picture a cook who, after each burnt dish, tears out a fresh page, writes one sentence on it and files it in a drawer. Before the next dish, the cook pulls the two or three pages that look relevant. Now and then the cook staples copies of the same tip together and drops tips that keep leading to burnt food into an "old advice" box.

The code does the same in six small steps.

1. **Grade.** The loop runs one task and a test grades it. Each attempt carries its task id, so a result is never credited to the wrong attempt (an idea from Human-Agent-Society/reef, which ties feedback to the exact recorded interaction). An attempt with no test outcome is ignored. This lives in `distill.py`.
2. **Write one lesson per failure.** A failed test becomes one Markdown file with a rule, a reason, a date, the source task and keywords. A function you supply turns the failure reason into the rule text, and the simulation supplies one. Failures are kept as lessons because a memory of wins alone cannot say what to avoid (an idea from Memento-Teams/Memento). Lesson changes are accepted only on test-graded evidence, and every change can be traced back to the attempt behind it (the acceptance idea in jennyzzt/dgm).
3. **Store as plain files.** The lesson files are the only truth. `INDEX.md` is a one-line-per-lesson list that can be deleted and rebuilt from them (an idea from tigerless-labs/agent-memory). Writes go to a temp file first and are then renamed, so a crash cannot leave half a lesson.
4. **Retrieve a few.** For each task the loop ranks active lessons by BM25 (a classic word-matching score), multiplied by a recency factor and a smoothed success rate. It keeps the top three. The success term means advice that already failed sinks in the ranking (Memento's value-aware ranking, done here with plain arithmetic instead of a learned policy). The one-line rule is the screening view, and the fuller reason is read only for lessons that make the cut (a layered-summary idea from volcengine/OpenViking, ideas only). Lessons can be scoped to a task family. Retrieval runs once per task, not once per run, which keeps the injected text short.
5. **Count outcomes.** The lessons the agent applied get one use, and a win or a loss, recorded in their files. Each lesson also keeps its last few outcomes. Write and read stay in separate modules, `distill.py` and `retrieve.py` (the retain versus recall split in vectorize-io/hindsight).
6. **Consolidate at the end of each round.** Near-duplicate lessons merge into the oldest one, keeping their combined counts and keywords. A lesson is retired when its recent win rate drops below a threshold after a minimum number of uses, or when a newer lesson on the same trigger contradicts it while it keeps losing. Retirement writes a reason and a link to the replacement and moves the file to `archive/`. Nothing is deleted (the supersede-instead-of-delete idea in tigerless-labs/agent-memory, with the version-history habit of reef). Retirements can be previewed first with `retire --dry-run`.

## R: Result

At the end of the season, the cook counts how many dishes came out right and how many pages are left in the drawer. The bench does that count.

The bench runs three simulated arms (no memory, memory without consolidation, memory with consolidation) over five rounds of 60 tasks, and reports pass rate and active lesson count per round, plus the recovery of the one family whose rule changes mid-run.

<!-- RESULT:START -->
**Simulation, not a live agent.** Mean over 8 seeds, 5 rounds of 60 tasks, 8 task families, one family's rule changes at task 150.

| Round | Pass rate: no memory | Pass rate: memory, no consolidation | Pass rate: memory + consolidation | Active lessons: no memory | Active lessons: memory, no consolidation | Active lessons: memory + consolidation |
|---|---|---|---|---|---|---|
| 1 | 0.037 | 0.569 | 0.569 | 0.0 | 25.9 | 8.8 |
| 2 | 0.042 | 0.838 | 0.840 | 0.0 | 35.6 | 10.5 |
| 3 | 0.052 | 0.819 | 0.819 | 0.0 | 46.5 | 11.9 |
| 4 | 0.058 | 0.890 | 0.906 | 0.0 | 53.1 | 12.8 |
| 5 | 0.042 | 0.896 | 0.910 | 0.0 | 59.4 | 13.8 |

Simulation, only the ledger family (the one whose rule changes), pass rate by round:

| Round | Tasks | no memory | memory, no consolidation | memory + consolidation |
|---|---|---|---|---|
| 1 | 52 | 0.058 | 0.519 | 0.519 |
| 2 | 59 | 0.000 | 0.847 | 0.864 |
| 3 (change) | 68 | 0.074 | 0.426 | 0.426 |
| 4 | 52 | 0.038 | 0.635 | 0.769 |
| 5 | 72 | 0.028 | 0.764 | 0.875 |

With consolidation the simulated pass rate went from 0.569 in round 1 to 0.910 in round 5, against 0.042 in round 5 with no memory, and it rose in 3 of 4 round-to-round steps.
After round 5 the lesson folder held 13.8 active lessons with consolidation and 59.4 without, out of 57.4 and 59.4 lessons written; retired lessons move to an archive folder and are kept.
In the ledger family the pass rate with consolidation was 0.864 in round 2, before the rule change, and 0.875 in round 5; without consolidation it was 0.764 in round 5.
Per run, consolidation merged 42.6 duplicate lessons and retired 1.0 as contradicted or failing.

Measured with python3 bench/run_bench.py, Python 3.12.13, arm64.
<!-- RESULT:END -->

## Quickstart

```bash
git clone https://github.com/wilsonwu-ai/lesson-loop
cd lesson-loop
python3 -m unittest discover -s tests
python3 bench/run_bench.py
```

Try the CLI on the sample lessons in `examples/lessons`:

```bash
python3 -m lesson_loop show examples/lessons
python3 -m lesson_loop query examples/lessons "money total for the invoice" --today 2026-02-01
python3 -m lesson_loop retire examples/lessons --dry-run
```

Write your own lesson, then run one simulation:

```bash
python3 -m lesson_loop add my-lessons --rule "Strip spaces before comparing names" --why "Names with a trailing space looked different"
python3 -m lesson_loop sim --seed 3 --csv sim.csv
```

To use it in your own agent loop, build a `Store`, pass your agent as a function `agent(task, lessons) -> AgentResult`, and call `Loop.run_task` and `Loop.end_round`. The agent reports the test outcome and, if it can, which lessons it actually used.

## How it works

| File | Job |
|---|---|
| `lesson_loop/store.py` | Lesson files with a small front matter block, atomic writes, `INDEX.md`, the `archive/` folder |
| `lesson_loop/distill.py` | A graded failed attempt becomes a candidate lesson; no test outcome, no lesson |
| `lesson_loop/retrieve.py` | BM25 times recency times smoothed success, top k |
| `lesson_loop/consolidate.py` | Merge duplicates, plan and apply retirements |
| `lesson_loop/loop.py` | One task at a time: retrieve, attempt, grade, distill, count, then consolidate each round |
| `lesson_loop/sim.py` | Seeded task families, the simulated agent, the rule change, CSV output |
| `lesson_loop/cli.py` | `sim`, `show`, `query`, `add`, `retire`, `consolidate` |
| `lesson_loop/textutil.py` | Tokens, keywords, token-set similarity |
| `bench/run_bench.py` | The three-arm bench, averaged over several seeds; `--quick` runs a small version |

## Limits

- The agent in the bench is a small seeded function, not a language model. It passes when it was shown the right rule and fails otherwise, with a little noise. The numbers show how the memory behaves under those assumptions, not how a real model would score.
- Merging uses overlap of words in the rule. It cannot read meaning, so a rule and its opposite can look alike. A guard stops merges when the rules differ in negation words such as "never", but other flips are only caught by the retirement rules.
- Credit assignment is rough. A lesson gets a win or a loss only when the agent says it applied it. If your agent cannot say, every lesson it was shown shares the result.
- The agent's own failure message is used to write the rule. If the test gives a vague reason, the lesson will be vague too.
- A retired lesson stays on disk in `archive/`. The folder the agent reads stays small, but the archive keeps growing. Delete it by hand if you do not need the history.
- One `Store` object should own a lesson folder at a time. Two processes writing the same folder are not handled.
- Thresholds (minimum uses, retire-below rate, window size, merge similarity) are plain settings, not tuned for any real workload.

## Built on ideas from

| Repo | Licence | Idea we took | Code copied |
|---|---|---|---|
| [Memento-Teams/Memento](https://github.com/Memento-Teams/Memento) | MIT | Keep failed attempts as stored cases and rank them by how they worked out, not by similarity alone | No |
| [vectorize-io/hindsight](https://github.com/vectorize-io/hindsight) | MIT | Keep the write path and the read path as separate named steps, and judge memory by what the agent does afterwards | No |
| [tigerless-labs/agent-memory](https://github.com/tigerless-labs/agent-memory) | MIT | Plain files as the truth with a rebuildable index, and retiring by status and reason instead of deleting | No |
| [Human-Agent-Society/reef](https://github.com/Human-Agent-Society/reef) | Apache-2.0 | Tie each result to the exact attempt before anything learns from it, and let a change in only after an evaluation step backs it | No |
| [jennyzzt/dgm](https://github.com/jennyzzt/dgm) | Apache-2.0 | Validate each change empirically against a benchmark, and keep each run's logs for later review | No |
| [volcengine/OpenViking](https://github.com/volcengine/OpenViking) | AGPL-3.0 (ideas only) | Layered detail, with a one-line view for screening and the full text loaded on demand, and retrieval scoped to a subset | No |

## License

MIT, see [LICENSE](LICENSE).
