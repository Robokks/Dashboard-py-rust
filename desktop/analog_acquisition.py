"""Compatibility import; implementation lives in desktop.plc.analog_acquisition."""
import sys as _sys
from .plc import analog_acquisition as _implementation
_sys.modules[__name__] = _implementation
