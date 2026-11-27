import contextlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path

from lesson_loop import cli
from lesson_loop.consolidate import plan_retirements
from lesson_loop.store import Store

EXAMPLES = Path(__file__).resolve().parent.parent / "examples" / "lessons"


def run(argv):
    """Call cli.main and return (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


def tree(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(Path(root).rglob("*")) if p.is_file()}


class CliTests(unittest.TestCase):
    def test_help_lists_every_subcommand(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as ctx:
            cli.main(["--help"])
        self.assertEqual(ctx.exception.code, 0)
        for name in ("sim", "show", "query", "add", "retire", "consolidate"):
            self.assertIn(name, out.getvalue())

    def test_a_subcommand_is_required(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as ctx:
            cli.main([])
        self.assertEqual(ctx.exception.code, 2)

    def test_add_then_show_then_query(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out, _ = run(["add", tmp, "--rule", "Strip spaces before comparing names",
                                "--why", "Names with trailing spaces looked different.",
                                "--keywords", "names,spaces", "--family", "mailer", "--today", "2026-01-02"])
            self.assertEqual(code, 0)
            self.assertTrue(out.startswith("added L"))
            lesson_id = out.split()[1]
            self.assertTrue((Path(tmp) / "INDEX.md").is_file())
            code, out, _ = run(["show", tmp])
            self.assertEqual(code, 0)
            self.assertIn("1 active, 0 retired", out)
            self.assertIn(lesson_id, out)
            code, out, _ = run(["query", tmp, "compare two names", "--today", "2026-01-03"])
            self.assertEqual(code, 0)
            self.assertIn(lesson_id, out)
            code, out, _ = run(["query", tmp, "zebra quantum", "--today", "2026-01-03"])
            self.assertEqual(code, 0)
            self.assertIn("no matching lessons", out)

    def test_adding_the_same_lesson_twice_changes_nothing(self):
        argv = ["add", None, "--rule", "Use UTC", "--why", "Zones drifted.", "--today", "2026-01-02"]
        with tempfile.TemporaryDirectory() as tmp:
            argv[1] = tmp
            run(argv)
            before = tree(tmp)
            code, out, _ = run(argv)
            self.assertEqual(code, 0)
            self.assertIn("already exists", out)
            self.assertEqual(tree(tmp), before)

    def test_show_on_the_examples(self):
        code, out, _ = run(["show", str(EXAMPLES)])
        self.assertEqual(code, 0)
        self.assertIn("3 active, 1 retired", out)
        self.assertIn("L-demo-dates", out)
        self.assertIn("contradicted by L-demo-dates", out)

    def test_query_on_the_examples_finds_the_money_lesson(self):
        code, out, _ = run(["query", str(EXAMPLES), "money total for the invoice", "--today", "2026-02-01"])
        self.assertEqual(code, 0)
        self.assertIn("L-demo-stale", out)

    def test_retire_dry_run_previews_and_changes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "lessons"
            shutil.copytree(EXAMPLES, work)
            before = tree(work)
            code, out, _ = run(["retire", str(work), "--dry-run"])
            self.assertEqual(code, 0)
            self.assertIn("would retire", out)
            self.assertIn("L-demo-stale", out)
            self.assertIn("nothing was changed", out)
            self.assertEqual(tree(work), before)

    def test_retire_applies_the_same_plan_without_dry_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "lessons"
            shutil.copytree(EXAMPLES, work)
            planned = [p.lesson_id for p in plan_retirements(Store(work))]
            code, out, _ = run(["retire", str(work)])
            self.assertEqual(code, 0)
            self.assertEqual(planned, ["L-demo-stale"])
            self.assertTrue((work / "archive" / "L-demo-stale.md").is_file())
            self.assertFalse((work / "L-demo-stale.md").exists())
            self.assertNotIn("L-demo-stale", (work / "INDEX.md").read_text(encoding="utf-8"))
            code, out, _ = run(["retire", str(work), "--dry-run"])
            self.assertIn("no retirements proposed", out)

    def test_consolidate_merges_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            for day in ("2026-01-02", "2026-01-03"):
                run(["add", tmp, "--rule", "Always strip spaces before comparing names", "--why", "w",
                     "--trigger", "strip", "--source-task", "task-" + day, "--today", day])
            self.assertEqual(len(Store(tmp).active()), 2)
            code, out, _ = run(["consolidate", tmp])
            self.assertEqual(code, 0)
            self.assertIn("1 merged, 0 retired", out)
            self.assertEqual(len(Store(tmp).active()), 1)

    def test_missing_folder_and_bad_date_are_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = str(Path(tmp) / "nope")
            for argv in (["show", missing], ["retire", missing, "--dry-run"], ["consolidate", missing],
                         ["query", missing, "x"]):
                code, _, err = run(argv)
                self.assertEqual(code, 2, argv)
                self.assertIn("not found", err)
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as ctx:
                cli.main(["query", tmp, "x", "--today", "yesterday"])
            self.assertEqual(ctx.exception.code, 2)

    def test_a_broken_lesson_file_is_reported_not_raised(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "Lbroken.md").write_text("not a lesson", encoding="utf-8")
            code, _, err = run(["show", tmp])
            self.assertEqual(code, 2)
            self.assertIn("Lbroken.md", err)

    def test_sim_prints_a_table_and_writes_a_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_csv = Path(tmp) / "sim.csv"
            code, out, _ = run(["sim", "--seed", "3", "--rounds", "2", "--tasks", "16", "--csv", str(out_csv)])
            self.assertEqual(code, 0)
            self.assertIn("| Round |", out)
            self.assertIn("seed 3", out)
            lines = out_csv.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 1 + 3 * 2)
            code2, out2, _ = run(["sim", "--seed", "3", "--rounds", "2", "--tasks", "16"])
            self.assertEqual(out, out2)


if __name__ == "__main__":
    unittest.main()
