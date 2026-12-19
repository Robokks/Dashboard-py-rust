"""Compatibility import; implementation lives in desktop.diagnostics.probes."""
import sys as _sys
from .diagnostics import probes as _implementation
_sys.modules[__name__] = _implementation
