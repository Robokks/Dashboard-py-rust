"""Compatibility import; implementation lives in desktop.operator.popup_config."""
import sys as _sys
from .operator import popup_config as _implementation
_sys.modules[__name__] = _implementation
