"""Compatibility import; implementation lives in desktop.configuration.profile."""
import sys as _sys
from .configuration import profile as _implementation
_sys.modules[__name__] = _implementation
