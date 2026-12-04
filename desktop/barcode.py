"""Compatibility import; implementation lives in desktop.operator.barcode."""
import sys as _sys
from .operator import barcode as _implementation
_sys.modules[__name__] = _implementation
