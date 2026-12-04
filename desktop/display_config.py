"""Compatibility import; implementation lives in desktop.configuration.display_config."""
import sys as _sys
from .configuration import display_config as _implementation
_sys.modules[__name__] = _implementation
