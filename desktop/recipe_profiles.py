"""Compatibility import; implementation lives in desktop.configuration.recipe_profiles."""
import sys as _sys
from .configuration import recipe_profiles as _implementation
_sys.modules[__name__] = _implementation
