"""Compatibility import; implementation lives in desktop.plc.plc_transactions."""
import sys as _sys
from .plc import plc_transactions as _implementation
_sys.modules[__name__] = _implementation
