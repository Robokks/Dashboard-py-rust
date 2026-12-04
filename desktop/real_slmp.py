"""Compatibility import; implementation lives in desktop.plc.real_slmp."""
import sys as _sys
from .plc import real_slmp as _implementation
_sys.modules[__name__] = _implementation
