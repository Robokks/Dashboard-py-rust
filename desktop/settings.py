"""Compatibility import; implementation lives in desktop.configuration.settings."""
import sys as _sys
from .configuration import settings as _implementation
_sys.modules[__name__] = _implementation
