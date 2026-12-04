"""Compatibility import; implementation lives in desktop.configuration.download_sources."""
import sys as _sys
from .configuration import download_sources as _implementation
_sys.modules[__name__] = _implementation
