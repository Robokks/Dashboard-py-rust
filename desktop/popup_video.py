"""Compatibility import; implementation lives in desktop.operator.popup_video."""
import sys as _sys
from .operator import popup_video as _implementation
_sys.modules[__name__] = _implementation
