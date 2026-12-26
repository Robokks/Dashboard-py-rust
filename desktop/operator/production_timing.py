"""Read-only PC timing from fresh sequence feedback, using a monotonic clock."""
from time import monotonic


class ProductionTiming:
    """One dashboard session; neither timer uses PLC duration registers."""

    def __init__(self, clock=monotonic):
        self.clock = clock
        self._previous = None
        self._last_sequence = None
        self._cycle = None
        self._rig = 0.0
        self._partial = False

    def invalidate(self):
        # A gap may contain an unobserved sequence transition. Never count it
        # as running, and do not imply that a partly observed cycle is exact.
        if self._last_sequence is True:
            self._partial = True
        self._previous = None

    def observe(self, sequence_on, max_gap):
        """Observe a verified Boolean; all other values mean unavailable."""
        if type(sequence_on) is not bool:
            self.invalidate()
            return
        now = self.clock()
        previous = self._previous
        if previous is not None and not 0 <= now - previous <= max_gap:
            self.invalidate()
            previous = None

        last = self._last_sequence
        if previous is not None and last is True:
            elapsed = now - previous
            self._rig += elapsed
            self._cycle += elapsed

        if sequence_on and last is not True:
            # Start a new cycle at the first ON sample. When no previous OFF
            # was observed immediately beforehand, its real start is unknown.
            self._cycle = 0.0
            self._partial = previous is None
        elif sequence_on and previous is None:
            self._partial = True

        self._last_sequence = sequence_on
        self._previous = now

    def snapshot(self):
        return {
            "cycle_time_ms": None if self._cycle is None else int(round(self._cycle * 1000)),
            "rig_runtime_ms": int(round(self._rig * 1000)),
            "cycle_partial": self._partial,
            "available": self._previous is not None,
        }
