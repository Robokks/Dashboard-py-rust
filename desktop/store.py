"""Compatibility import; implementation lives in desktop.storage.store."""
import sys as _sys
from .storage import store as _implementation
_sys.modules[__name__] = _implementation
