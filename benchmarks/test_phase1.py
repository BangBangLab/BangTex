"""Small traces with hand-computable schedules for the Phase 1 diagnostics."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).parent / "profiling"), *sys.path]):
    from cpu import summarize
    from phase1_model import analyze, read_trace, replay, Task, timeline


class Attribution(unittest.TestCase):
    def test_inclusive_stacks_are_counted_only_once_in_partition(self):
        result = summarize("""
----+----
3 hb_shape_plan_execute
measure_native_node
zlinebreak
buildpage
----+----
2 getnext
macrocall
----+----
5 unknown
""")
        self.assertEqual(result["samples"], 10)
        self.assertEqual(result["exclusive_samples"], {"shaping": 3, "expansion": 2, "other": 5})
        self.assertEqual(result["named_stack_samples"]["paragraph_breaking"], 3)
        self.assertEqual(result["named_stack_samples"]["page_builder"], 3)

    def test_rejects_malformed_trace_and_impossible_prefetch(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "1.trace"
            header = "100 85 0 0 0 1\n2 32 30 10 35 25\n"
            row = "N 60 70 90 4 12 3\n"
            path.write_text(header + row)
            stats, tasks = read_trace(path)
            self.assertEqual(stats["read_overlap_cap_ns"], 5)
            self.assertEqual(tasks["N"], [Task(60, 70, 90, 4, 12, 3)])
            for bad in (header, header + row.replace("90", "65"),
                        header.replace("35 25", "35 15") + row,
                        header + row.replace("N ", "I ")):
                with self.subTest(trace=bad), self.assertRaises(ValueError):
                    path.write_text(bad)
                    read_trace(path)


class Schedule(unittest.TestCase):
    def test_immediate_read_must_pay_all_costs(self):
        tasks = [Task(0, 200, 200, 8, 65, 7)]
        events, gaps, peak = timeline(tasks)
        self.assertEqual((gaps, peak), ([0], 1))
        for workers in (2, 4, 8):
            self.assertEqual(replay(tasks, events, workers), 0)
            self.assertEqual(replay(tasks, events, workers, batch=8, handoff=13, copy64=3), -22)

    def test_do_not_overlap_work_with_itself_or_cross_a_pass_boundary(self):
        tasks = [Task(0, 10, 20, 2, 8, 1), Task(10, 20, 20, 2, 8, 4)]
        events, gaps, peak = timeline(tasks)
        self.assertEqual((gaps, peak), ([0, 0], 2))
        self.assertEqual(replay(tasks, events, 1), 0)
        self.assertEqual(replay(tasks, events, 2), 10)
        self.assertEqual(replay(tasks, events, 2, batch=2), 0)
        results = analyze([tasks, tasks], dict(copy64_ns=1, window64_ns=2, window1_ns=3))
        self.assertEqual(results["saved_ns"]["ideal"][8], 20)
        self.assertEqual(results["peak_outstanding"], 2)
        self.assertEqual(results["first_use"], {"dimensions": 2, "release": 2})

    def test_later_task_consumed_first_and_wait_delays_future_dispatch(self):
        tasks = [Task(0, 20, 35, 2, 8, 1), Task(20, 25, 25, 2, 8, 2),
                 Task(25, 35, 35, 2, 8, 5)]
        events, _, _ = timeline(tasks)
        # Worker 1 runs from 0 to 20, worker 2 from 0 to 5 and then 5 to 15.
        self.assertEqual(replay(tasks, events, 2), 15)
        self.assertEqual(replay(tasks, events, 3), 15)
        with self.assertRaises(ValueError):
            timeline([tasks[0]._replace(used=21), tasks[1]])

    def test_partial_overlap_and_batch_result_cost_paid_once(self):
        tasks = [Task(0, 10, 14, 2, 8, 1)]
        self.assertEqual(replay(tasks, timeline(tasks)[0], 2), 4)
        tasks.append(Task(10, 14, 14, 2, 8, 1))
        self.assertEqual(replay(tasks, timeline(tasks)[0], 2, batch=2, handoff=5), -5)
