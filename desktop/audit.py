"""Compatibility import; implementation lives in desktop.security.audit."""
import sys as _sys
from .security import audit as _implementation
_sys.modules[__name__] = _implementation
