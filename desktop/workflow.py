"""Compatibility import; implementation lives in desktop.operator.workflow."""
import sys as _sys
from .operator import workflow as _implementation
_sys.modules[__name__] = _implementation
