"""Compatibility import; implementation lives in desktop.plc.sim_plc."""
import sys as _sys
from .plc import sim_plc as _implementation
_sys.modules[__name__] = _implementation
