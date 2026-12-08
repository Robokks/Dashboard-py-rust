"""Remember an approved PLC configuration only across a clean, idle shutdown.

This is a commissioning convenience, not a safety or authentication boundary.
Protect the project configuration with OS permissions. An approval is consumed
before connecting, and is never produced by a crash or a failed transfer.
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
