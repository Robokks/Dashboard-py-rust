"""Compatibility import; implementation lives in desktop.plc.tag_workbook."""
import sys as _sys
from .plc import tag_workbook as _implementation
_sys.modules[__name__] = _implementation
