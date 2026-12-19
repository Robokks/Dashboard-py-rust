"""Crash-released OS file lock for a single project/DB owner."""
import os
from pathlib import Path

class ProjectLock:
    def __init__(self,root):
        self.path=Path(root)/".project.lock"
        self.handle=None

    def acquire(self):
        self.handle=self.path.open("a+b")
        try:
            self.handle.seek(0,os.SEEK_END)
            if not self.handle.tell():self.handle.write(b"0");self.handle.flush()
            self.handle.seek(0)
            if os.name=="nt":
                import msvcrt
                msvcrt.locking(self.handle.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(self.handle.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            self.handle.close();self.handle=None
            raise RuntimeError("Project is already open or lock unavailable") from None

    def close(self):
        if self.handle:
            self.handle.close();self.handle=None
