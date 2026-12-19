"""Compatibility import; implementation lives in desktop.plc.digital_acquisition."""
import sys as _sys
from .plc import digital_acquisition as _implementation
_sys.modules[__name__] = _implementation
