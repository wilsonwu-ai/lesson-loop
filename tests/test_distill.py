import unittest

from lesson_loop.distill import Attempt, default_rule_fn, distill_attempt, trigger_of
from lesson_loop.store import make_id


def boom(attempt):
    raise AssertionError("the rule callback must not run without a failed test")


def writer(attempt):
    return "Always do X for " + attempt.family, "Because the test said so"


class DistillTests(unittest.TestCase):
    def test_no_test_outcome_means_no_lesson(self):
        attempt = Attempt("t1", "mailer", "compare names", None, "strip_spaces: names kept spaces")
        self.assertIsNone(distill_attempt(attempt, boom, "2026-01-02"))

    def test_a_pass_makes_no_lesson(self):
        attempt = Attempt("t1", "mailer", "compare names", True)
        self.assertIsNone(distill_attempt(attempt, boom, "2026-01-02"))

    def test_failure_without_a_reason_makes_no_lesson(self):
        for reason in ("", "   "):
            attempt = Attempt("t1", "mailer", "compare names", False, reason)
            self.assertIsNone(distill_attempt(attempt, boom, "2026-01-02"))

    def test_failure_becomes_one_lesson_with_the_callback_rule(self):
        attempt = Attempt("t9", "mailer", "compare names with spaces", False, "strip_spaces: names kept spaces")
        lesson = distill_attempt(attempt, writer, "2026-01-02")
        self.assertEqual(lesson.rule, "Always do X for mailer")
        self.assertEqual(lesson.why, "Because the test said so")
        self.assertEqual(lesson.trigger, "strip_spaces")
        self.assertEqual(lesson.source_task, "t9")
        self.assertEqual(lesson.created, "2026-01-02")
        self.assertEqual(lesson.family, "mailer")
        # hand-worked: "with" is a stopword, the other three words are kept in text order
        self.assertEqual(lesson.keywords, ["compare", "names", "spaces"])
        self.assertEqual(lesson.status, "active")
        self.assertEqual((lesson.uses, lesson.wins, lesson.losses), (0, 0, 0))
        self.assertEqual(lesson.id, make_id("t9", "strip_spaces", "Always do X for mailer"))

    def test_empty_rule_from_the_callback_makes_no_lesson(self):
        attempt = Attempt("t1", "f", "text here", False, "why: nothing")
        self.assertIsNone(distill_attempt(attempt, lambda a: ("   ", "w"), "2026-01-02"))

    def test_trigger_of(self):
        self.assertEqual(trigger_of("Date Format: expected ISO"), "date_format")
        self.assertEqual(trigger_of("no colon at all"), "no_colon_at_all")
        self.assertLessEqual(len(trigger_of("word " * 30)), 40)

    def test_default_rule_fn_uses_text_after_the_colon(self):
        rule, why = default_rule_fn(Attempt("t", "f", "x", False, "key: do the thing"))
        self.assertEqual(rule, "do the thing")
        self.assertTrue(why)
        rule, _ = default_rule_fn(Attempt("t", "f", "x", False, "plain reason"))
        self.assertEqual(rule, "plain reason")


if __name__ == "__main__":
    unittest.main()
