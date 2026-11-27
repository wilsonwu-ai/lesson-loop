import math
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from helpers import make_lesson
from lesson_loop.retrieve import RetrieveConfig, bm25_scores, recency_factor, retrieve_lessons, success_rate
from lesson_loop.store import Store

NOW = date(2026, 1, 2)


def planted():
    return [
        make_lesson("La", "Strip spaces from both ends before comparing names",
                    keywords=["compare", "names", "whitespace"], family="mailer"),
        make_lesson("Lb", "Write every date in ISO form", keywords=["date", "format", "invoice"], family="ledger"),
        make_lesson("Lc", "Sort with a stable sort", keywords=["sort", "order", "records"], family="roster"),
        make_lesson("Ld", "Store timestamps in UTC", keywords=["time", "zone", "timestamp"], family="parser"),
        make_lesson("Le", "Check totals after parsing them", keywords=["compare", "totals"], family="ledger"),
    ]


class RetrieveTests(unittest.TestCase):
    def test_bm25_matches_a_hand_worked_example(self):
        # two docs, query "a". N=2, df=1: idf = ln(1 + 1.5/1.5) = ln 2.
        # doc0 has length 2 and the average length is 1.5, so with k1=1.5, b=0.75:
        # norm = 1 + 1.5 * (0.25 + 0.75 * 2 / 1.5) = 2.875, numerator = 1 * 2.5.
        scores = bm25_scores([["a", "b"], ["c"]], ["a"])
        self.assertAlmostEqual(scores[0], math.log(2) * 2.5 / 2.875, places=9)
        self.assertEqual(scores[1], 0.0)

    def test_planted_query_puts_the_matching_lesson_first(self):
        hits = retrieve_lessons(planted(), "compare two names that carry trailing whitespace", NOW)
        self.assertEqual(hits[0].lesson.id, "La")
        self.assertGreater(hits[0].score, hits[1].score)
        self.assertEqual(hits[1].lesson.id, "Le")  # shares only the word "compare"

    def test_each_planted_query_finds_its_own_lesson(self):
        queries = {
            "Lb": "which date format does the invoice need",
            "Lc": "keep the order of sorted records",
            "Ld": "what time zone for this timestamp",
        }
        for expected, query in queries.items():
            self.assertEqual(retrieve_lessons(planted(), query, NOW)[0].lesson.id, expected)

    def test_no_shared_word_returns_nothing(self):
        self.assertEqual(retrieve_lessons(planted(), "zebra quantum", NOW), [])

    def test_family_filter_scopes_the_pool(self):
        hits = retrieve_lessons(planted(), "compare", NOW, family="ledger")
        self.assertEqual([h.lesson.id for h in hits], ["Le"])

    def test_retired_lessons_are_never_returned(self):
        lessons = planted()
        lessons[0].retire("old")
        ids = [h.lesson.id for h in retrieve_lessons(lessons, "compare names whitespace", NOW)]
        self.assertNotIn("La", ids)

    def test_k_defaults_to_three_and_can_change(self):
        lessons = [make_lesson(f"L{i}", "same words here", keywords=["alpha"]) for i in range(5)]
        self.assertEqual(len(retrieve_lessons(lessons, "alpha", NOW)), 3)
        self.assertEqual(len(retrieve_lessons(lessons, "alpha", NOW, k=1)), 1)
        self.assertEqual(len(retrieve_lessons(lessons, "alpha", NOW, k=9)), 5)
        # identical scores are broken by id, so the order is stable
        self.assertEqual([h.lesson.id for h in retrieve_lessons(lessons, "alpha", NOW)], ["L0", "L1", "L2"])

    def test_a_better_record_ranks_higher_on_identical_text(self):
        good = make_lesson("Lgood", "same words", keywords=["alpha"], uses=10, wins=9, losses=1)
        bad = make_lesson("Lbad", "same words", keywords=["alpha"], uses=10, wins=1, losses=9)
        hits = retrieve_lessons([bad, good], "alpha", NOW)
        self.assertEqual([h.lesson.id for h in hits], ["Lgood", "Lbad"])

    def test_a_newer_lesson_ranks_higher_on_identical_text(self):
        old = make_lesson("Lold", "same words", keywords=["alpha"], created="2025-01-02")
        new = make_lesson("Lnew", "same words", keywords=["alpha"], created="2026-01-02")
        hits = retrieve_lessons([old, new], "alpha", NOW)
        self.assertEqual([h.lesson.id for h in hits], ["Lnew", "Lold"])

    def test_success_rate_is_smoothed(self):
        lesson = make_lesson("Ls", "r", uses=3, wins=2, losses=1)
        # hand-worked: (2 + 1) / (3 + 1 + 1) = 0.6
        self.assertAlmostEqual(success_rate(lesson, RetrieveConfig()), 0.6, places=9)
        self.assertAlmostEqual(success_rate(make_lesson("Lz", "r"), RetrieveConfig()), 0.5, places=9)

    def test_recency_factor(self):
        cfg = RetrieveConfig(half_life_days=90.0, recency_floor=0.5)
        self.assertEqual(recency_factor(NOW.isoformat(), NOW, cfg), 1.0)
        # one half-life old: 0.5 + 0.5 * 0.5 = 0.75
        self.assertAlmostEqual(recency_factor((NOW - timedelta(days=90)).isoformat(), NOW, cfg), 0.75, places=9)
        self.assertEqual(recency_factor("not a date", NOW, cfg), 1.0)
        # ten half-lives old: 0.5 + 0.5 * 2**-10, close to the floor but above it
        far = recency_factor((NOW - timedelta(days=900)).isoformat(), NOW, cfg)
        self.assertAlmostEqual(far, 0.5 + 0.5 / 1024, places=9)

    def test_deleting_the_index_changes_no_retrieval_result(self):
        query = "compare two names that carry trailing whitespace"
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            for lesson in planted():
                store.save(lesson)
            index = store.rebuild_index()
            before_text = index.read_text(encoding="utf-8")
            before = [(h.lesson.id, h.score) for h in retrieve_lessons(store.active(), query, NOW)]
            index.unlink()
            fresh = Store(tmp)
            self.assertEqual(fresh.rebuild_index().read_text(encoding="utf-8"), before_text)
            after = [(h.lesson.id, h.score) for h in retrieve_lessons(fresh.active(), query, NOW)]
            self.assertEqual(before, after)
            self.assertTrue(Path(tmp, "INDEX.md").is_file())


if __name__ == "__main__":
    unittest.main()
