"""PC duration counters are session-local and never count communication gaps."""
import unittest

from desktop.operator.production_timing import ProductionTiming


class ProductionTimingTest(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.timer = ProductionTiming(clock=lambda: self.now)

    def at(self, when, state, gap=1.0, *, status="default"):
        self.now = when
        if status == "default":
            status = int(state) if type(state) is bool else None
        self.timer.observe(state, status, gap)
        return self.timer.snapshot()

    def test_live_cycle_and_total(self):
        self.assertIsNone(self.at(0, False)["cycle_time_ms"])
        self.assertEqual(self.at(1, True)["cycle_time_ms"], 0)
        self.assertEqual(self.at(1.5, True)["cycle_time_ms"], 500)
        stop = self.at(2, False)
        self.assertEqual(stop["cycle_time_ms"], 1000)
        self.assertEqual(stop["rig_runtime_ms"], 1000)
        self.assertFalse(stop["cycle_partial"])
        self.assertEqual(self.at(8, False)["rig_runtime_ms"], 1000)
        self.assertEqual(self.at(9, True)["cycle_time_ms"], 0)
        stop = self.at(10, False)
        self.assertEqual(stop["cycle_time_ms"], 1000)
        self.assertEqual(stop["rig_runtime_ms"], 2000)
        self.assertFalse(stop["cycle_partial"])

    def test_restart_resets_total(self):
        self.at(0, False)
        self.at(1, True)
        self.at(2, False)
        other = ProductionTiming(clock=lambda: self.now)
        self.assertEqual(other.snapshot()["rig_runtime_ms"], 0)
        self.assertIsNone(other.snapshot()["cycle_time_ms"])

    def test_lost_communication_does_not_count(self):
        self.at(0, False)
        self.at(1, True)
        self.at(2, True)
        lost = self.at(2.1, None)
        self.assertFalse(lost["available"])
        self.assertTrue(lost["cycle_partial"])
        resumed = self.at(100, True)
        self.assertEqual(resumed["rig_runtime_ms"], 1000)
        self.assertTrue(resumed["cycle_partial"])
        finished = self.at(101, False)
        self.assertEqual(finished["cycle_time_ms"], 2000)
        self.assertEqual(finished["rig_runtime_ms"], 2000)
        self.assertTrue(finished["cycle_partial"])
        self.assertFalse(self.at(102, True)["cycle_partial"])

    def test_long_poll_gap_and_initial_on_mark_partial(self):
        self.assertTrue(self.at(0, True)["cycle_partial"])
        self.at(0.5, True)
        stopped = self.at(20, False)
        self.assertEqual(stopped["rig_runtime_ms"], 500)
        self.assertEqual(stopped["cycle_time_ms"], 500)
        self.assertTrue(stopped["cycle_partial"])

    def test_invalid_value_never_becomes_on(self):
        self.at(0, False)
        self.assertFalse(self.at(0.5, 1)["cycle_available"])
        self.assertEqual(self.timer.snapshot()["rig_runtime_ms"], 0)
        self.assertFalse(self.at(1, "true")["cycle_available"])

    def test_invalidate_after_complete_does_not_mark_partial(self):
        self.at(0, False)
        self.at(1, True)
        self.at(2, False)
        self.timer.invalidate()
        self.assertFalse(self.timer.snapshot()["cycle_partial"])
        self.assertTrue(self.at(10, True)["cycle_partial"])



    def test_run_lamp_and_sequence_are_independent(self):
        self.at(0, False, status=0)
        self.at(1, False, status=1)
        state = self.at(2, False, status=1)
        self.assertIsNone(state["cycle_time_ms"])
        self.assertEqual(state["rig_runtime_ms"], 1000)
        # Sequence starts while the lamp remains on; only cycle resets.
        self.at(3, True, status=1)
        fault = self.at(4, True, status=2)
        self.assertEqual(fault["cycle_time_ms"], 1000)
        self.assertEqual(fault["rig_runtime_ms"], 3000)
        stopped = self.at(5, False, status=3)
        self.assertEqual(stopped["cycle_time_ms"], 2000)
        self.assertEqual(stopped["rig_runtime_ms"], 3000)
        self.at(6, False, status=1)
        self.assertEqual(self.at(7, False, status=0)["rig_runtime_ms"], 4000)

    def test_invalid_run_feedback_does_not_invalidate_cycle(self):
        self.at(0, False, status=0)
        self.at(1, True, status=1)
        self.at(2, True, status=1)
        gap = self.at(3, True, status=None)
        self.assertTrue(gap["cycle_available"])
        self.assertFalse(gap["rig_available"])
        self.assertEqual(gap["cycle_time_ms"], 2000)
        self.assertEqual(gap["rig_runtime_ms"], 1000)
        self.at(4, True, status=1)
        self.assertEqual(self.at(5, False, status=0)["rig_runtime_ms"], 2000)

    def test_invalid_sequence_feedback_does_not_invalidate_run_lamp(self):
        self.at(0, False, status=1)
        state = self.at(1, None, status=1)
        self.assertFalse(state["cycle_available"])
        self.assertTrue(state["rig_available"])
        self.assertEqual(state["rig_runtime_ms"], 1000)

    def test_run_lamp_rejects_invalid_status_and_does_not_count_gaps(self):
        self.at(0, False, status=1)
        self.at(1, False, status=1)
        for tick, status in enumerate((True, 1.0, "1", -1, 4, None), 2):
            state = self.at(tick, False, status=status)
            self.assertFalse(state["rig_available"])
            self.assertEqual(state["rig_runtime_ms"], 1000)
        self.at(20, False, status=1)
        self.assertEqual(self.at(40, False, status=1)["rig_runtime_ms"], 1000)
        self.assertEqual(self.at(41, False, status=1)["rig_runtime_ms"], 2000)
        self.timer.invalidate()
        self.assertFalse(self.timer.snapshot()["rig_available"])
        self.assertEqual(self.at(42, False, status=1)["rig_runtime_ms"], 2000)

if __name__ == "__main__":
    unittest.main()
