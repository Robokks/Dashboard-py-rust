"""Compatibility import; implementation lives in desktop.recording.log_recovery."""
import sys as _sys
from .recording import log_recovery as _implementation
_sys.modules[__name__] = _implementation
