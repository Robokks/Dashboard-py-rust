"""Recording writer capability registry (contract shared by runtime and UI).

SQLite is always the crash-safe journal.  Every other format is produced from
that journal by an export strategy.  A format is only *available* when its
writer dependency imports successfully, so the UI never advertises a format
that would fail at runtime.
"""
from __future__ import annotations

import importlib.util
from dataclasses import dataclass

WRITER_NAMES: tuple[str, ...] = ("sqlite", "csv", "tdms", "parquet", "hdf5")

# writer -> (python module that must import, pip requirement shown to the user)
_DEPENDENCIES: dict[str, tuple[str, str] | None] = {
    "sqlite": None,
    "csv": None,
    "tdms": ("nptdms", "npTDMS"),
    "parquet": ("pyarrow", "pyarrow"),
    "hdf5": ("h5py", "h5py"),
}


@dataclass(frozen=True)
class WriterCapability:
    name: str
    available: bool
    reason: str = ""


def _module_present(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def writer_capabilities() -> dict[str, WriterCapability]:
    result: dict[str, WriterCapability] = {}
    for name in WRITER_NAMES:
        dependency = _DEPENDENCIES[name]
        if dependency is None or _module_present(dependency[0]):
            result[name] = WriterCapability(name, True, "")
        else:
            result[name] = WriterCapability(
                name, False,
                f"{name.upper()} writer is not installed: install '{dependency[1]}' "
                f"(pip install {dependency[1]})")
    return result


def available_writers() -> tuple[str, ...]:
    return tuple(name for name, cap in writer_capabilities().items() if cap.available)


def require_writer(name: str) -> None:
    """Raise ValueError with an actionable message when *name* cannot be used."""
    caps = writer_capabilities()
    if name not in caps:
        raise ValueError(f"Unsupported logger writer {name!r}; choose one of {', '.join(WRITER_NAMES)}")
    if not caps[name].available:
        raise ValueError(caps[name].reason)
