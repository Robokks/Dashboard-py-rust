"""Compatibility import; implementation lives in desktop.recording.logging_engine."""
import sys as _sys
from .recording import logging_engine as _implementation
_sys.modules[__name__] = _implementation
