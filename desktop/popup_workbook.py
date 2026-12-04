"""Compatibility import; implementation lives in desktop.operator.popup_workbook."""
import sys as _sys
from .operator import popup_workbook as _implementation
_sys.modules[__name__] = _implementation
