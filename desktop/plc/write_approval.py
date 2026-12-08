"""Persistent write preference for the administrator-configured real PLC map.

This is not a safety or authentication boundary. Protect the project files with
OS permissions. The default applies only to an existing saved real map; actual
writes require fresh healthy acquisition and operation-specific guards.
"""
import hashlib
import json

def fingerprint(connection,mapping):
    raw=json.dumps({"version":1,"connection":connection,"mapping":mapping},
                   sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()

def consume(path,connection,mapping):
    try:
        if not path.exists():return False
        value=path.read_text(encoding="ascii")
        path.unlink()
        return value==fingerprint(connection,mapping)
    except (OSError,UnicodeError,ValueError):
        return False

def save(path,connection,mapping):
    tmp=path.with_suffix(".tmp")
    tmp.write_text(fingerprint(connection,mapping),encoding="ascii")
    tmp.replace(path)


def matches(path,connection,mapping):
    """Read persistent approval without consuming it on every application launch."""
    try:return path.read_text(encoding="ascii")==fingerprint(connection,mapping)
    except (OSError,UnicodeError,ValueError):return False


def default_enabled(path,connection,mapping,*,saved_map):
    """Migrate an existing saved map with no legacy approval file to enabled.

    Explicit disable, corrupt preferences and mismatched fingerprints are not
    treated as absence. A saved map is still validated before any actual write.
    """
    if not saved_map:return False
    try:
        value=path.read_text(encoding="ascii")
    except FileNotFoundError:
        save(path,connection,mapping)
        return True
    except (OSError,UnicodeError,ValueError):
        return False
    return value==fingerprint(connection,mapping)

def disable(path):
    tmp=path.with_suffix(".tmp")
    tmp.write_text("disabled",encoding="ascii")
    tmp.replace(path)
