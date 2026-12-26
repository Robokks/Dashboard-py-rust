"""Read-only PC timing from fresh sequence and Machine Run lamp feedback."""
from time import monotonic


class ProductionTiming:
    """One dashboard session; neither timer uses PLC duration registers."""

    def __init__(self, clock=monotonic):
        self.clock = clock
        self._previous = None
        self._last_sequence = None
        self._cycle = None
        self._partial = False
        self._rig_previous = None
        self._last_run = False
        self._rig = 0.0

    def _invalidate_cycle(self):
        # A gap may contain an unobserved sequence transition. Never imply
        # that a partly observed cycle is exact.
        if self._last_sequence is True:
            self._partial = True
        self._previous = None

    def invalidate(self):
        self._invalidate_cycle()
        self._rig_previous = None

    def observe(self, sequence_on, bench_status, max_gap):
        """Observe independently verified sequence and canonical bench status."""
        now = self.clock()
        self._observe_cycle(sequence_on, now, max_gap)
        self._observe_rig(bench_status, now, max_gap)

    def _observe_cycle(self, sequence_on, now, max_gap):
        if type(sequence_on) is not bool:
            self._invalidate_cycle()
            return
        previous = self._previous
        if previous is not None and not 0 <= now - previous <= max_gap:
            self._invalidate_cycle()
            previous = None

        last = self._last_sequence
        if previous is not None and last is True:
            self._cycle += now - previous

        if sequence_on and last is not True:
            # Start a new cycle at the first ON sample. When no previous OFF
            # was observed immediately beforehand, its real start is unknown.
            self._cycle = 0.0
            self._partial = previous is None
        elif sequence_on and previous is None:
            self._partial = True

        self._last_sequence = sequence_on
        self._previous = now

    def _observe_rig(self, bench_status, now, max_gap):
        # Same canonical status as the Machine Run lamp:
        # 0 idle, 1 running, 2 fault, 3 emergency stop.
        if type(bench_status) is not int or bench_status not in (0, 1, 2, 3):
            self._rig_previous = None
            return
        previous = self._rig_previous
        if previous is not None and self._last_run and 0 <= now - previous <= max_gap:
            self._rig += now - previous
        self._last_run = bench_status == 1
        self._rig_previous = now

    def snapshot(self):
        return {
            "cycle_time_ms": None if self._cycle is None else int(round(self._cycle * 1000)),
            "rig_runtime_ms": int(round(self._rig * 1000)),
            "cycle_partial": self._partial,
            "available": self._previous is not None,
            "cycle_available": self._previous is not None,
            "rig_available": self._rig_previous is not None,
        }
