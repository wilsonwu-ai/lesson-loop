import contextlib
import importlib.util
import io
import unittest
from pathlib import Path

BENCH = Path(__file__).resolve().parent.parent / "bench" / "run_bench.py"


def load_bench():
    spec = importlib.util.spec_from_file_location("lesson_loop_run_bench", BENCH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class BenchTests(unittest.TestCase):
    def test_quick_bench_prints_the_tables_and_the_measured_line(self):
        bench = load_bench()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = bench.main(["--quick"])
        text = out.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("| Round | Pass rate: no memory |", text)
        self.assertIn("Active lessons: memory + consolidation", text)
        self.assertIn("Simulation", text)
        self.assertEqual(text.strip().splitlines()[-1].split(",")[0], "Measured with python3 bench/run_bench.py")
        self.assertNotIn("/Users", text)
        self.assertNotIn("Traceback", text)

    def test_quick_bench_is_deterministic(self):
        bench = load_bench()
        self.assertEqual(bench.render(quick=True), bench.render(quick=True))

    def test_unknown_flag_is_rejected(self):
        bench = load_bench()
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(bench.main(["--nope"]), 2)

    def test_table_has_one_row_per_round(self):
        text = load_bench().render(quick=True)
        rows = [l for l in text.splitlines() if l.startswith("| ") and l.split("|")[1].strip().isdigit()]
        # quick run: 3 rounds in the main table (flip table rows start with "N" or "N (change)")
        main_rows = [l for l in rows if len(l.split("|")) == 9]
        self.assertEqual(len(main_rows), 3)


if __name__ == "__main__":
    unittest.main()
