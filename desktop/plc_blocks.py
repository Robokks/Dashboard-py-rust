"""Compatibility import; implementation lives in desktop.plc.plc_blocks."""
import sys as _sys
from .plc import plc_blocks as _implementation
_sys.modules[__name__] = _implementation
