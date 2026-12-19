"""Compatibility import; implementation lives in desktop.plc.plc_engineering."""
import sys as _sys
from .plc import plc_engineering as _implementation
_sys.modules[__name__] = _implementation
