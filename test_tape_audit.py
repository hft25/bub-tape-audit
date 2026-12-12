"""Exercise positional matching and CLI exit codes using synthetic tape entries."""

import json
import subprocess
import sys
import tempfile
import unittest
from itertools import permutations
from pathlib import Path

from tape_audit import audit


ROOT = Path(__file__).resolve().parent


def entry(run_id, kind, items):
    key = "calls" if kind == "tool_call" else "results"
    record = {"kind": kind, "meta": {"run_id": run_id}, "payload": {key: items}}
    return json.dumps(record).encode()


def run_cli(path):
    return subprocess.run(
        [sys.executable, str(ROOT / "tape_audit.py"), str(path)],
        capture_output=True,
        text=True,
    )


class TapeAuditTests(unittest.TestCase):
    def test_three_batches_in_every_valid_interleaving(self):
        entries = {}
        for run_id, size in enumerate((1, 2, 3), start=1):
            entries[run_id] = entry(str(run_id), "tool_call", [{}] * size)
            entries[-run_id] = entry(str(run_id), "tool_result", ["ok"] * size)
        checked = 0
        for order in permutations(entries):
            # 正数表示调用，负数表示结果。每批结果必须在本批调用之后写入。
            if any(order.index(step) > order.index(-step) for step in (1, 2, 3)):
                continue
            with self.subTest(order=order):
                report = audit(entries[key] for key in order)
                self.assertEqual(report["paired"], 6)
                self.assertEqual(report["issues"], [])
            checked += 1
        self.assertEqual(checked, 90)

    def test_interleaved_batches_finish_in_reverse_order(self):
        result = run_cli(ROOT / "examples" / "interleaved.jsonl")
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["paired"], 3)
        self.assertEqual(report["issues"], [])

    def test_equal_totals_can_hide_three_different_problems(self):
        result = run_cli(ROOT / "examples" / "mismatch.jsonl")
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual((report["calls"], report["results"], report["paired"]), (3, 3, 2))
        self.assertEqual((report["missing"], report["extra"], report["unknown"]), (1, 1, 1))
        self.assertEqual(report["issues"], [
            {"code": "unknown_result", "run_id": "step-b", "line": 4, "call_line": 2, "position": 1},
            {"code": "extra_result", "run_id": "step-b", "line": 4, "position": 2},
            {"code": "missing_result", "run_id": "step-a", "line": 1, "position": 2},
        ])

    def test_truncated_tail_preserves_earlier_pairs_and_source(self):
        data = (ROOT / "examples" / "interleaved.jsonl").read_bytes()
        data += entry("tail", "tool_call", [{"id": "t"}]) + b'\n{"kind": "tool_result",'
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "cut.jsonl"
            path.write_bytes(data)
            result = run_cli(path)
            self.assertEqual(path.read_bytes(), data)
        self.assertEqual(result.returncode, 2, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["paired"], 3)
        self.assertEqual(report["invalid_lines"], 1)
        self.assertEqual(report["issues"], [
            {"code": "invalid_json", "line": 7},
            {"code": "missing_result", "run_id": "tail", "line": 6, "position": 1},
        ])

    def test_reused_id_supersedes_only_its_own_unanswered_batch(self):
        report = audit([
            entry("a", "tool_call", [{"id": "old"}]),
            entry("b", "tool_call", [{"id": "other"}]),
            entry("a", "tool_call", [{"id": "new"}]),
            entry("a", "tool_result", ["done"]),
            entry("b", "tool_result", ["done"]),
        ])
        self.assertEqual(report["paired"], 2)
        self.assertEqual(report["issues"], [
            {"code": "missing_result", "run_id": "a", "line": 1, "position": 1},
        ])

    def test_unmatched_and_duplicate_results_are_extra(self):
        report = audit([
            entry("orphan", "tool_result", ["x"]),
            entry("a", "tool_call", [{"id": "1"}]),
            entry("a", "tool_result", ["ok"]),
            entry("a", "tool_result", ["duplicate"]),
        ])
        self.assertEqual([issue["line"] for issue in report["issues"]], [1, 4])
        self.assertEqual(report["extra"], 2)

    def test_empty_results_and_unanswered_calls(self):
        report = audit([
            entry("a", "tool_call", [{"id": "1"}, {"id": "2"}]),
            entry("a", "tool_result", []),
            entry("b", "tool_call", [{"id": "3"}]),
        ])
        self.assertEqual(report["missing"], 3)
        self.assertEqual([issue["position"] for issue in report["issues"]], [1, 2, 1])

    def test_invalid_rows_are_reported_without_guessing_run_ids(self):
        report = audit([
            b"",
            b"\xff",
            b"null",
            entry("", "tool_call", [{}]),
            entry(None, "tool_result", ["x"]),
            entry("a", "tool_call", [None]),
            entry("b", "tool_result", "not a list"),
            entry("ok", "tool_call", [{"id": "1"}]),
            entry("ok", "tool_result", [{"kind": "tool", "message": "failed"}]),
        ])
        self.assertEqual(report["invalid_lines"], 6)
        self.assertEqual(report["paired"], 1)
        self.assertEqual([issue["line"] for issue in report["issues"]], list(range(2, 8)))
        self.assertEqual(report["unknown"], 0)

    def test_report_omits_arguments_and_result_content(self):
        report = audit([
            entry("a", "tool_call", [{"arguments": "private"}]),
            entry("a", "tool_result", [{"kind": "unknown", "message": "private"}]),
        ])
        self.assertEqual(report["unknown"], 1)
        self.assertNotIn("private", json.dumps(report))


if __name__ == "__main__":
    unittest.main()
