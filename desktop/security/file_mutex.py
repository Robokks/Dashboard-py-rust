"""Bounded, crash-released cross-process lock for shared local account/audit files."""
from contextlib import contextmanager
from pathlib import Path
from time import monotonic,sleep
import os

@contextmanager
def file_mutex(path,timeout=5):
    path=Path(path)
    with path.open("a+b") as handle:
        handle.seek(0,os.SEEK_END)
        if not handle.tell():handle.write(b"0");handle.flush()
        deadline=monotonic()+timeout
        while True:
            handle.seek(0)
            try:
                if os.name=="nt":
                    import msvcrt
                    msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
                break
            except OSError:
                if monotonic()>=deadline:raise RuntimeError("Shared security file is busy") from None
                sleep(.025)
        try:yield
        finally:
            handle.seek(0)
            if os.name=="nt":msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1)
            else:fcntl.flock(handle.fileno(),fcntl.LOCK_UN)
