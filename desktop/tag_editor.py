"""Compatibility import; implementation lives in desktop.plc.tag_editor."""
import sys as _sys
from .plc import tag_editor as _implementation
_sys.modules[__name__] = _implementation
