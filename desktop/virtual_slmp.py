"""Compatibility import; implementation lives in desktop.plc.virtual_slmp."""
import sys as _sys
from .plc import virtual_slmp as _implementation
_sys.modules[__name__] = _implementation
