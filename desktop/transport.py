"""Compatibility import; implementation lives in desktop.plc.transport."""
import sys as _sys
from .plc import transport as _implementation
_sys.modules[__name__] = _implementation
