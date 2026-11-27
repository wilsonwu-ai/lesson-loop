import random
import tempfile
import unittest
from pathlib import Path

from helpers import make_lesson
from lesson_loop.consolidate import (
    ConsolidateConfig, consolidate_store, merge_duplicates, plan_retirements,
)
from lesson_loop.store import Store, record_use
from lesson_loop.textutil import jaccard

OLD_RULE = "Write every date in ISO form, year then month then day"
NEW_RULE = "Write every date day first, then month, then year"


def snapshot(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(Path(root).rglob("*")) if p.is_file()}


class ConsolidateTests(unittest.TestCase):
    def test_near_duplicates_merge_and_keep_combined_counts(self):
        first = make_lesson("L1", "Always strip spaces before comparing names", trigger="strip", family="f",
                            keywords=["names", "spaces"], uses=3, wins=2, losses=1, recent="WLW",
                            created="2026-01-01")
        second = make_lesson("L2", "Always strip the spaces before comparing names", trigger="strip", family="f",
                             keywords=["names", "trim"], uses=4, wins=4, losses=0, recent="WWWW",
                             created="2026-01-05")
        # hand-worked: 6 shared tokens out of 7 in the union, 6/7 is above 0.8
        self.assertGreaterEqual(jaccard(first.rule, second.rule), 0.8)
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            store.save(first)
            store.save(second)
            report = consolidate_store(store, ConsolidateConfig())
            self.assertEqual(report.merged, [("L2", "L1")])
            fresh = Store(tmp)
            self.assertEqual([l.id for l in fresh.active()], ["L1"])
            keeper = fresh.get("L1")
            self.assertEqual((keeper.uses, keeper.wins, keeper.losses), (7, 6, 1))
            self.assertEqual(keeper.keywords, ["names", "spaces", "trim"])
            self.assertEqual(keeper.recent, "WWWWLW")   # "WWWW" + "WLW", last six
            dup = fresh.get("L2")
            self.assertEqual(dup.status, "retired")
            self.assertEqual(dup.superseded_by, "L1")
            self.assertEqual(dup.retired_reason, "merged into L1")
            self.assertTrue((Path(tmp) / "archive" / "L2.md").is_file())
            self.assertFalse((Path(tmp) / "L2.md").exists())

    def test_different_trigger_or_family_is_not_merged(self):
        base = dict(keywords=["x"], family="f", trigger="t")
        a = make_lesson("La", "Always strip spaces before comparing names", **base)
        b = make_lesson("Lb", "Always strip spaces before comparing names", **{**base, "trigger": "other"})
        c = make_lesson("Lc", "Always strip spaces before comparing names", **{**base, "family": "g"})
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            for l in (a, b, c):
                store.save(l)
            self.assertEqual(merge_duplicates(store), [])
            self.assertEqual(len(store.active()), 3)

    def test_opposite_polarity_rules_are_not_merged(self):
        a = make_lesson("La", "Always strip spaces before comparing the names in the list", trigger="t")
        b = make_lesson("Lb", "Never strip spaces before comparing the names in the list", trigger="t",
                        created="2026-01-02")
        cfg = ConsolidateConfig(merge_threshold=0.75)
        # hand-worked: 8 shared tokens of 10 in the union is 0.8, above the 0.75 threshold,
        # so only the negation guard keeps these two apart
        self.assertGreater(jaccard(a.rule, b.rule), cfg.merge_threshold)
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            store.save(a)
            store.save(b)
            self.assertEqual(merge_duplicates(store, cfg), [])

    def test_a_lesson_that_keeps_losing_is_retired_after_the_minimum_uses(self):
        cfg = ConsolidateConfig()
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            lesson = make_lesson("Lx", "Some advice", trigger="t")
            store.save(lesson)
            retired_at = None
            for n in range(1, 10):
                record_use(lesson, False, cfg.window)
                store.save(lesson)
                consolidate_store(store, cfg)
                if store.get("Lx").status == "retired":
                    retired_at = n
                    break
            self.assertEqual(retired_at, cfg.min_uses)
            self.assertTrue(store.get("Lx").retired_reason.startswith("failing: "))
            self.assertTrue((Path(tmp) / "archive" / "Lx.md").is_file())

    def test_retirement_matches_an_independent_window_calculation(self):
        cfg = ConsolidateConfig(retire_below=0.4013)   # no k/n with n <= 6 equals this
        for seed in range(25):
            rng = random.Random(seed)
            outcomes = [rng.random() < 0.55 for _ in range(18)]
            expected = None
            for n in range(1, len(outcomes) + 1):
                window = outcomes[max(0, n - cfg.window):n]
                if n >= cfg.min_uses and sum(window) / len(window) < cfg.retire_below:
                    expected = n
                    break
            with tempfile.TemporaryDirectory() as tmp:
                store = Store(tmp)
                lesson = make_lesson("Lr", "Some advice", trigger="t")
                store.save(lesson)
                actual = None
                for n, won in enumerate(outcomes, start=1):
                    record_use(lesson, won, cfg.window)
                    store.save(lesson)
                    consolidate_store(store, cfg)
                    if store.get("Lr").status == "retired":
                        actual = n
                        break
            self.assertEqual(actual, expected, f"seed {seed}")

    def test_one_stray_loss_does_not_retire_a_good_lesson(self):
        cfg = ConsolidateConfig()
        lesson = make_lesson("Lg", "Good advice", trigger="t", uses=12, wins=11, losses=1, recent="WWWWWL")
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            store.save(lesson)
            self.assertEqual(plan_retirements(store, cfg), [])

    def test_a_newer_contradicting_lesson_retires_the_failing_one(self):
        self.assertLess(jaccard(OLD_RULE, NEW_RULE), 0.8)
        cfg = ConsolidateConfig()
        old = make_lesson("Lold", OLD_RULE, trigger="date_format", family="ledger", created="2026-01-01",
                          uses=12, wins=11, losses=1, recent="WWWWWL")
        new = make_lesson("Lnew", NEW_RULE, trigger="date_format", family="ledger", created="2026-03-01")
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            store.save(old)
            store.save(new)
            self.assertEqual(plan_retirements(store, cfg), [])   # one trailing loss is not enough
            record_use(old, False, cfg.window)                    # recent is now WWWWLL
            store.save(old)
            plan = plan_retirements(store, cfg)
            self.assertEqual([p.lesson_id for p in plan], ["Lold"])
            self.assertEqual(plan[0].reason, "contradicted by Lnew")
            self.assertEqual(plan[0].superseded_by, "Lnew")
            consolidate_store(store, cfg)
            self.assertEqual([l.id for l in Store(tmp).active()], ["Lnew"])
            self.assertEqual(Store(tmp).get("Lold").superseded_by, "Lnew")

    def test_no_contradiction_without_a_healthy_newer_rival(self):
        cfg = ConsolidateConfig()
        old = make_lesson("Lold", OLD_RULE, trigger="date_format", created="2026-01-01",
                          uses=12, wins=10, losses=2, recent="WWWWLL")
        alone = [old]
        failing_rival = make_lesson("Lnew", NEW_RULE, trigger="date_format", created="2026-03-01",
                                    uses=2, wins=0, losses=2, recent="LL")
        for lessons in (alone, alone + [failing_rival]):
            with tempfile.TemporaryDirectory() as tmp:
                store = Store(tmp)
                for l in lessons:
                    store.save(l)
                self.assertEqual(plan_retirements(store, cfg), [])

    def test_dry_run_plan_changes_nothing_on_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            store.save(make_lesson("Lbad", "Bad advice", trigger="t", uses=8, wins=1, losses=7, recent="LLLLLL"))
            store.rebuild_index()
            before = snapshot(tmp)
            plan = plan_retirements(store)
            self.assertEqual([p.lesson_id for p in plan], ["Lbad"])
            self.assertEqual(snapshot(tmp), before)
            self.assertEqual(store.get("Lbad").status, "active")

    def test_a_second_pass_changes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            store.save(make_lesson("L1", "Always strip spaces before comparing names", trigger="s"))
            store.save(make_lesson("L2", "Always strip the spaces before comparing names", trigger="s",
                                   created="2026-01-02"))
            store.save(make_lesson("L3", "Bad advice", trigger="b", uses=6, wins=0, losses=6, recent="LLLLLL"))
            first = consolidate_store(store)
            self.assertEqual(len(first.merged), 1)
            self.assertEqual(len(first.retired), 1)
            after_first = snapshot(tmp)
            second = consolidate_store(Store(tmp))
            self.assertEqual((second.merged, second.retired), ([], []))
            self.assertEqual(snapshot(tmp), after_first)

    def test_nothing_is_ever_deleted(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            ids = ["L1", "L2", "L3"]
            store.save(make_lesson("L1", "Always strip spaces before comparing names", trigger="s"))
            store.save(make_lesson("L2", "Always strip the spaces before comparing names", trigger="s",
                                   created="2026-01-02"))
            store.save(make_lesson("L3", "Bad advice", trigger="b", uses=6, wins=0, losses=6, recent="LLLLLL"))
            consolidate_store(store)
            self.assertEqual([l.id for l in Store(tmp).all()], ids)
            self.assertEqual(len(Store(tmp).active()), 1)
            self.assertEqual(len(list(Path(tmp, "archive").glob("*.md"))), 2)


if __name__ == "__main__":
    unittest.main()
