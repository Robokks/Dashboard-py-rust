"""Compatibility import; implementation lives in desktop.plc.slmp."""
import sys as _sys
from .plc import slmp as _implementation
_sys.modules[__name__] = _implementation
