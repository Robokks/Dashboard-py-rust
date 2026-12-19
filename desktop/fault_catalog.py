"""Compatibility import; implementation lives in desktop.operator.fault_catalog."""
import sys as _sys
from .operator import fault_catalog as _implementation
_sys.modules[__name__] = _implementation
