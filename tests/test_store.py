import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import make_lesson
from lesson_loop.store import Lesson, Store, from_text, make_id, record_use, to_text


class StoreTests(unittest.TestCase):
    def test_lesson_round_trips_through_disk(self):
        lesson = make_lesson(
            "Lab12", 'Quote "names": strip spaces, then compare', why="Because of: café",
            keywords=["names", "spaces"], uses=5, wins=3, losses=2, recent="WLWLW",
            family="mailer", trigger="strip_spaces", source_task="t0001", created="2026-02-03",
        )
        with tempfile.TemporaryDirectory() as tmp:
            Store(tmp).save(lesson)
            self.assertTrue((Path(tmp) / "Lab12.md").is_file())
            loaded = Store(tmp).get("Lab12")  # a fresh Store reads the file, not a cache
        self.assertEqual(loaded, lesson)

    def test_text_round_trip(self):
        lesson = make_lesson("Lx1", "A rule", keywords=["one", "two"], uses=2, wins=1, losses=1, recent="WL")
        self.assertEqual(from_text(to_text(lesson)), lesson)

    def test_bad_files_are_rejected(self):
        with self.assertRaises(ValueError):
            from_text("no front matter here")
        with self.assertRaises(ValueError):
            from_text('---\nid: "x"\nrule: "r"\n')            # never closed
        with self.assertRaises(ValueError):
            from_text('---\nrule: "r"\n---\n')                 # no id
        with self.assertRaises(ValueError):
            from_text('---\nid: "x"\nrule: "r"\nstatus: "weird"\n---\n')

    def test_index_lists_active_lessons_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            keep = make_lesson("Laaa1", "Keep this rule", family="alpha")
            gone = make_lesson("Lbbb2", "Drop this rule", family="beta")
            store.save(keep)
            store.save(gone)
            gone.retire("tested and failed", "Laaa1")
            store.save(gone)
            store.rebuild_index()
            text = (Path(tmp) / "INDEX.md").read_text(encoding="utf-8")
            self.assertIn("Laaa1", text)
            self.assertIn("Keep this rule", text)
            self.assertNotIn("Lbbb2", text)
            self.assertNotIn("Drop this rule", text)

    def test_retired_lesson_moves_to_archive_and_keeps_its_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            lesson = make_lesson("Lold1", "Old advice")
            store.save(lesson)
            lesson.retire("it stopped working", "Lnew2")
            store.save(lesson)
            root_files = sorted(p.name for p in Path(tmp).glob("*.md"))
            archived = sorted(p.name for p in (Path(tmp) / "archive").glob("*.md"))
            self.assertEqual(archived, ["Lold1.md"])
            self.assertNotIn("Lold1.md", root_files)
            back = Store(tmp).get("Lold1")
            self.assertEqual(back.status, "retired")
            self.assertEqual(back.retired_reason, "it stopped working")
            self.assertEqual(back.superseded_by, "Lnew2")
            self.assertEqual(Store(tmp).active(), [])

    def test_failed_write_leaves_the_old_file_and_no_temp_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            lesson = make_lesson("La1", "old rule")
            store.save(lesson)
            lesson.rule = "new rule"
            with mock.patch("lesson_loop.store.os.replace", side_effect=OSError("boom")):
                with self.assertRaises(OSError):
                    Store(tmp).save(lesson)
            leftovers = [p.name for p in Path(tmp).iterdir() if p.name.startswith(".tmp-")]
            self.assertEqual(leftovers, [])
            self.assertEqual(Store(tmp).get("La1").rule, "old rule")

    def test_ids_are_deterministic_and_depend_on_inputs(self):
        a = make_id("t1", "trig", "rule one")
        self.assertEqual(a, make_id("t1", "trig", "rule one"))
        self.assertNotEqual(a, make_id("t2", "trig", "rule one"))
        self.assertNotEqual(a, make_id("t1", "trig", "rule two"))

    def test_unsafe_ids_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                Store(tmp).save(make_lesson("../escape", "x"))

    def test_record_use_keeps_a_sliding_window(self):
        lesson = Lesson(id="Lw1", rule="r")
        for won in (True, False, False, True):
            record_use(lesson, won, window=3)
        # hand-worked: outcomes W L L W, last three are L L W
        self.assertEqual((lesson.uses, lesson.wins, lesson.losses), (4, 2, 2))
        self.assertEqual(lesson.recent, "LLW")

    def test_trailing_losses(self):
        cases = {"": 0, "WLL": 2, "LLL": 3, "LW": 0, "WWL": 1}
        for recent, expected in cases.items():
            self.assertEqual(Lesson(id="Lt", rule="r", recent=recent).trailing_losses(), expected)

    def test_all_is_sorted_by_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            for lid in ("Lc", "La", "Lb"):
                store.save(make_lesson(lid, "rule " + lid))
            self.assertEqual([l.id for l in Store(tmp).all()], ["La", "Lb", "Lc"])


if __name__ == "__main__":
    unittest.main()
