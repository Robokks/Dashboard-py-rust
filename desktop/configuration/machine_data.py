"""Resolve the administrator-configured Windows machine-wide data selection.

A deployment which opts in using the machine environment must not silently
fall back to a different Windows user's data. Development and demo operation
without that machine setting keep their existing behavior.
"""
import os
import re
from pathlib import Path


def machine_value(name):
    if os.name != "nt":
        return None
    import winreg
    key_path = r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path, 0, winreg.KEY_READ) as key:
        try:
            value, kind = winreg.QueryValueEx(key, name)
        except FileNotFoundError:
            return None
    if kind not in (winreg.REG_SZ, winreg.REG_EXPAND_SZ) or not isinstance(value, str):
        raise ValueError(f"Invalid machine setting: {name}")
    return value


def apply_machine_data(*, read=machine_value, environ=None):
    """Apply a configured shared root before resolving a project or opening data."""
    env = os.environ if environ is None else environ
    root_value = read("DASHBOARD_DATA")
    if root_value is None:
        return False

    root = Path(root_value)
    profile = read("DASHBOARD_PROFILE")
    if profile is None:
        profile = "seal-press-demo"
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", profile):
        raise ValueError("Invalid machine DASHBOARD_PROFILE")
    # Do not expand %USERPROFILE% (or other per-account environment variables).
    if not root_value.strip() or not root.is_absolute() or "%" in root_value:
        raise ValueError("Machine DASHBOARD_DATA must be an absolute, shared directory path")
    if not root.is_dir() or not (root / profile).is_dir():
        raise RuntimeError(
            f"Shared project is missing or inaccessible: {root / profile}. "
            "Verify the machine data path and folder permissions; no new project was created."
        )

    profile_dir = read("DASHBOARD_PROFILE_DIR")
    if profile_dir is not None:
        if not Path(profile_dir).is_absolute() or "%" in profile_dir or not Path(profile_dir).is_dir():
            raise ValueError("Machine DASHBOARD_PROFILE_DIR must be an existing absolute shared directory")

    # The machine selection takes priority even over an old per-user variable.
    env["DASHBOARD_DATA"] = str(root)
    env["DASHBOARD_PROFILE"] = profile
    env["DASHBOARD_DATA_LAYOUT"] = "auto"
    if profile_dir is None:
        env.pop("DASHBOARD_PROFILE_DIR", None)
    else:
        env["DASHBOARD_PROFILE_DIR"] = profile_dir
    return True
