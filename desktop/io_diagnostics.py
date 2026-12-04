"""Compatibility import; implementation lives in desktop.plc.io_diagnostics."""
import sys as _sys
from .plc import io_diagnostics as _implementation
_sys.modules[__name__] = _implementation
