"""Compatibility import; implementation lives in desktop.diagnostics.resources."""
import sys as _sys
from .diagnostics import resources as _implementation
_sys.modules[__name__] = _implementation
