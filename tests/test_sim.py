import csv
import tempfile
import unittest
from pathlib import Path

from lesson_loop.consolidate import ConsolidateConfig
from lesson_loop.sim import (
    ARMS, FAMILIES, PITFALLS, SimConfig, SimTask, expected_rule, format_table, make_agent,
    make_tasks, run_all, run_arm, sim_rule_fn, write_csv,
)
from lesson_loop.distill import Attempt
from lesson_loop.store import Lesson
from lesson_loop.textutil import jaccard

NO_FLIP = 10 ** 6


def pooled(cfg_kwargs, seeds, arm, round_index):
    passes = tasks = 0
    for seed in seeds:
        cfg = SimConfig(seed=seed, **cfg_kwargs)
        with tempfile.TemporaryDirectory() as tmp:
            stat = run_arm(cfg, arm, Path(tmp)).rounds[round_index]
        passes += stat.passes
        tasks += stat.tasks
    return passes / tasks


class SuiteTests(unittest.TestCase):
    def test_before_and_after_rules_are_too_different_to_merge(self):
        threshold = ConsolidateConfig().merge_threshold
        for key, before, after in PITFALLS:
            self.assertLess(jaccard(before, after), threshold, key)
        self.assertEqual(len({p[0] for p in PITFALLS}), len(PITFALLS))
        self.assertEqual(len(PITFALLS), len(FAMILIES))

    def test_tasks_depend_only_on_the_seed(self):
        cfg = SimConfig(seed=3, rounds=2, tasks_per_round=10)
        self.assertEqual(make_tasks(cfg), make_tasks(cfg))
        self.assertNotEqual(make_tasks(cfg), make_tasks(SimConfig(seed=4, rounds=2, tasks_per_round=10)))
        self.assertEqual(len(make_tasks(cfg)), 20)
        self.assertEqual([t.index for t in make_tasks(cfg)], list(range(20)))

    def test_the_rule_flips_for_one_family_at_the_change_point(self):
        cfg = SimConfig(rounds=2, tasks_per_round=10, flip_family="ledger")   # change at task 10
        before, after = PITFALLS[0][1], PITFALLS[0][2]
        self.assertEqual(cfg.flip_index, 10)
        self.assertEqual(expected_rule(cfg, "ledger", 9), before)
        self.assertEqual(expected_rule(cfg, "ledger", 10), after)
        self.assertEqual(expected_rule(cfg, "roster", 15), PITFALLS[1][1])

    def test_config_is_validated(self):
        with self.assertRaises(ValueError):
            SimConfig(n_families=9)
        with self.assertRaises(ValueError):
            SimConfig(n_families=2, flip_family="router")
        with self.assertRaises(ValueError):
            SimConfig(rounds=0)

    def test_agent_follows_the_first_lesson_for_its_pitfall(self):
        task = SimTask("t0001", 0, "ledger", "ledger01 misc01")
        right = Lesson(id="Lr", rule=PITFALLS[0][1], trigger="date_format")
        wrong = Lesson(id="Lw", rule=PITFALLS[0][2], trigger="date_format")
        other = Lesson(id="Lo", rule="Something else", trigger="stable_sort")
        sure = make_agent(SimConfig(noise=0.0, luck=0.0))
        self.assertEqual(sure(task, [other, right, wrong]), sure(task, [right]))
        result = sure(task, [other, right, wrong])
        self.assertTrue(result.outcome)
        self.assertEqual(result.applied, ("Lr",))
        stale = sure(task, [wrong, right])          # the wrong lesson is ranked first, so it is followed
        self.assertFalse(stale.outcome)
        self.assertEqual(stale.applied, ("Lw",))
        self.assertTrue(stale.failure_reason.startswith("date_format:"))
        self.assertIn(PITFALLS[0][1], stale.failure_reason)
        none = sure(task, [other])
        self.assertFalse(none.outcome)
        self.assertEqual(none.applied, ())

    def test_luck_and_noise_extremes(self):
        task = SimTask("t0001", 0, "ledger", "ledger01 misc01")
        right = Lesson(id="Lr", rule=PITFALLS[0][1], trigger="date_format")
        self.assertTrue(make_agent(SimConfig(luck=1.0))(task, []).outcome)
        flaky = make_agent(SimConfig(noise=1.0))(task, [right])
        self.assertFalse(flaky.outcome)
        self.assertTrue(flaky.failure_reason.startswith("flaky:"))

    def test_rule_writer_takes_the_rule_from_the_failure_message(self):
        attempt = Attempt("t1", "ledger", "x", False, "date_format: Write dates well")
        rule, why = sim_rule_fn(attempt)
        self.assertEqual(rule, "Write dates well")
        self.assertTrue(why)


class RunTests(unittest.TestCase):
    CFG = dict(rounds=4, tasks_per_round=40)

    def test_same_seed_gives_the_same_run(self):
        cfg = SimConfig(seed=11, **self.CFG)
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            first, second = run_all(cfg, Path(a)), run_all(cfg, Path(b))
            for arm in ARMS:
                self.assertEqual(first[arm].rounds, second[arm].rounds)
                self.assertEqual(first[arm].records, second[arm].records)

    def test_no_memory_arm_writes_nothing_and_barely_passes(self):
        cfg = SimConfig(seed=2, **self.CFG)
        with tempfile.TemporaryDirectory() as tmp:
            result = run_arm(cfg, "none", Path(tmp))
            self.assertEqual(result.store.all(), [])
            self.assertEqual(sum(s.active_lessons for s in result.rounds), 0)
            rate = sum(s.passes for s in result.rounds) / sum(s.tasks for s in result.rounds)
        self.assertLess(rate, 0.15)

    def test_lessons_raise_the_pass_rate_from_the_first_round_to_the_last(self):
        kw = dict(rounds=5, tasks_per_round=40, flip_at=NO_FLIP)
        seeds = range(1, 5)
        for arm in ("memory", "consolidate"):
            first = pooled(kw, seeds, arm, 0)
            last = pooled(kw, seeds, arm, 4)
            self.assertGreater(last, first + 0.15, arm)
            self.assertGreater(last, pooled(kw, seeds, "none", 4) + 0.4, arm)

    def test_without_consolidation_nothing_is_retired_and_the_folder_grows(self):
        cfg = SimConfig(seed=5, **self.CFG)
        with tempfile.TemporaryDirectory() as tmp:
            result = run_arm(cfg, "memory", Path(tmp))
            lessons = result.store.all()
            self.assertTrue(all(l.status == "active" for l in lessons))
            self.assertGreater(len(lessons), 20)
            counts = [s.active_lessons for s in result.rounds]
        self.assertEqual(counts, sorted(counts))

    def test_consolidation_keeps_the_active_folder_much_smaller(self):
        kw = dict(rounds=5, tasks_per_round=40)
        grown = kept = 0
        for seed in range(1, 5):
            cfg = SimConfig(seed=seed, **kw)
            with tempfile.TemporaryDirectory() as tmp:
                results = run_all(cfg, Path(tmp))
                grown += results["memory"].rounds[-1].active_lessons
                kept += results["consolidate"].rounds[-1].active_lessons
                consolidated = results["consolidate"].store
                self.assertEqual(
                    len([p for p in Path(consolidated.root).glob("L*.md")]),
                    len(consolidated.active()),
                )
                self.assertEqual(results["consolidate"].rounds[-1].total_lessons, len(consolidated.all()))
        self.assertLess(kept * 2, grown)

    def test_the_stale_lesson_is_retired_and_the_replacement_takes_over(self):
        before, after = PITFALLS[0][1], PITFALLS[0][2]
        good = 0
        seeds = range(1, 7)
        for seed in seeds:
            cfg = SimConfig(seed=seed, rounds=5, tasks_per_round=40, flip_at=80)
            with tempfile.TemporaryDirectory() as tmp:
                store = run_arm(cfg, "consolidate", Path(tmp)).store
                stale = [l for l in store.all()
                         if l.trigger == "date_format" and l.rule == before and l.status == "retired"
                         and not l.retired_reason.startswith("merged into")]
                fresh = [l for l in store.active()
                         if l.trigger == "date_format" and l.rule == after and l.wins > 0]
                still_active = [l for l in store.active() if l.rule == before]
            if stale and fresh and not still_active:
                good += 1
        self.assertGreaterEqual(good, 4)

    def test_the_changed_family_recovers_with_consolidation(self):
        kw = dict(rounds=5, tasks_per_round=40, flip_at=80)
        flip_passes = flip_tasks = 0
        for seed in range(1, 7):
            with tempfile.TemporaryDirectory() as tmp:
                last = run_arm(SimConfig(seed=seed, **kw), "consolidate", Path(tmp)).rounds[-1]
            flip_passes += last.flip_passes
            flip_tasks += last.flip_tasks
        self.assertGreater(flip_tasks, 10)
        self.assertGreater(flip_passes / flip_tasks, 0.5)

    def test_unknown_arm_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                run_arm(SimConfig(), "magic", Path(tmp))

    def test_csv_and_table_report_every_round(self):
        cfg = SimConfig(seed=1, rounds=3, tasks_per_round=20)
        with tempfile.TemporaryDirectory() as tmp:
            results = run_all(cfg, Path(tmp) / "runs")
            out = Path(tmp) / "out.csv"
            write_csv(results, out)
            with open(out, encoding="utf-8", newline="") as handle:
                rows = list(csv.DictReader(handle))
            table = format_table(results)
        self.assertEqual(len(rows), len(ARMS) * 3)
        for row in rows:
            stat = results[row["arm"]].rounds[int(row["round"]) - 1]
            self.assertEqual(int(row["passes"]), stat.passes)
            self.assertAlmostEqual(float(row["pass_rate"]), stat.pass_rate, places=3)
        self.assertEqual(len(table.splitlines()), 2 + 3)
        self.assertIn("no memory", table)


if __name__ == "__main__":
    unittest.main()
