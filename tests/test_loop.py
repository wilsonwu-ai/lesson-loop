import tempfile
import types
import unittest
from datetime import date

from helpers import make_lesson
from lesson_loop.consolidate import Report
from lesson_loop.distill import default_rule_fn
from lesson_loop.loop import AgentResult, Loop, LoopConfig
from lesson_loop.store import Store

DAY = date(2026, 1, 2)


def task(task_id="t1", text="alpha beta gamma", family="f"):
    return types.SimpleNamespace(id=task_id, family=family, text=text)


class LoopTests(unittest.TestCase):
    def test_a_task_with_no_test_outcome_creates_no_lesson_and_no_credit(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            store.save(make_lesson("Lx", "Some rule", keywords=["alpha"]))
            agent = lambda t, lessons: AgentResult(None, "looked fine to me", ("Lx",))
            record = Loop(store, agent, default_rule_fn).run_task(task(), DAY)
            self.assertIsNone(record.passed)
            self.assertEqual(record.new_lesson, "")
            self.assertEqual([l.id for l in Store(tmp).all()], ["Lx"])
            self.assertEqual(Store(tmp).get("Lx").uses, 0)

    def test_a_failed_test_writes_exactly_one_lesson(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            agent = lambda t, lessons: AgentResult(False, "key: do the right thing", ())
            record = Loop(store, agent, default_rule_fn).run_task(task("t7"), DAY)
            lessons = Store(tmp).all()
            self.assertEqual(len(lessons), 1)
            self.assertEqual(record.new_lesson, lessons[0].id)
            self.assertEqual(lessons[0].source_task, "t7")
            self.assertEqual(lessons[0].rule, "do the right thing")
            self.assertEqual(lessons[0].created, "2026-01-02")

    def test_a_pass_writes_no_lesson_but_credits_the_applied_lesson(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            store.save(make_lesson("Lx", "Some rule", keywords=["alpha"]))
            store.save(make_lesson("Ly", "Other rule", keywords=["alpha"]))
            agent = lambda t, lessons: AgentResult(True, "", ("Lx",))
            Loop(store, agent, default_rule_fn).run_task(task(), DAY)
            fresh = Store(tmp)
            self.assertEqual(len(fresh.all()), 2)
            lx, ly = fresh.get("Lx"), fresh.get("Ly")
            self.assertEqual((lx.uses, lx.wins, lx.losses, lx.recent), (1, 1, 0, "W"))
            self.assertEqual((ly.uses, ly.wins, ly.losses), (0, 0, 0))

    def test_unlisted_applied_means_every_shown_lesson_is_credited(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            store.save(make_lesson("Lx", "Some rule", keywords=["alpha"]))
            store.save(make_lesson("Ly", "Other rule", keywords=["alpha"]))
            agent = lambda t, lessons: AgentResult(False, "", None)
            record = Loop(store, agent, default_rule_fn).run_task(task(), DAY)
            self.assertEqual(sorted(record.applied), ["Lx", "Ly"])
            for lid in ("Lx", "Ly"):
                self.assertEqual(Store(tmp).get(lid).losses, 1)

    def test_the_agent_is_shown_only_matching_active_lessons(self):
        seen = []

        def agent(t, lessons):
            seen.append([l.id for l in lessons])
            return AgentResult(True)

        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            store.save(make_lesson("Lhit", "Alpha advice", keywords=["alpha"]))
            store.save(make_lesson("Lmiss", "Unrelated advice", keywords=["zebra"]))
            retired = make_lesson("Lold", "Alpha advice", keywords=["alpha"])
            retired.retire("old")
            store.save(retired)
            Loop(store, agent, default_rule_fn).run_task(task(), DAY)
        self.assertEqual(seen, [["Lhit"]])

    def test_no_memory_arm_shows_nothing_and_stores_nothing(self):
        seen = []

        def agent(t, lessons):
            seen.append(list(lessons))
            return AgentResult(False, "key: some rule", ())

        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            loop = Loop(store, agent, default_rule_fn, LoopConfig(use_memory=False))
            loop.run_task(task(), DAY)
            self.assertIsNone(loop.end_round())
            self.assertEqual(Store(tmp).all(), [])
        self.assertEqual(seen, [[]])

    def test_end_round_consolidates_only_when_asked(self):
        for flag, expect_report in ((True, True), (False, False)):
            with tempfile.TemporaryDirectory() as tmp:
                store = Store(tmp)
                loop = Loop(store, lambda t, l: AgentResult(True), default_rule_fn, LoopConfig(consolidate=flag))
                result = loop.end_round()
                self.assertEqual(isinstance(result, Report), expect_report)
                self.assertTrue((store.root / "INDEX.md").is_file())


if __name__ == "__main__":
    unittest.main()
