"""Compatibility import; implementation lives in desktop.recording.logger_journal."""
import sys as _sys
from .recording import logger_journal as _implementation
_sys.modules[__name__] = _implementation
