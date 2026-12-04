"""Compatibility import; implementation lives in desktop.recording.viewers."""
import sys as _sys
from .recording import viewers as _implementation
_sys.modules[__name__] = _implementation
