"""Compatibility import; implementation lives in desktop.security.auth."""
import sys as _sys
from .security import auth as _implementation
_sys.modules[__name__] = _implementation
