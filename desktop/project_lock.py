"""Compatibility import; implementation lives in desktop.security.project_lock."""
import sys as _sys
from .security import project_lock as _implementation
_sys.modules[__name__] = _implementation
