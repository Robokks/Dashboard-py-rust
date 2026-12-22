"""Common repository factory; dialect-specific SQL stays inside adapters."""
from typing import Protocol
from pathlib import Path

class ReportRepository(Protocol):
    def history(self): ...
    def report_history(self,filters): ...
    def detail(self, uid): ...
    def close(self): ...

class Storage(ReportRepository,Protocol):
    def register(self, key, serial, part, model, operator="Demo operator", shift="Demo", variant=None): ...
    def report(self, key, test_id, snapshot): ...
    def fault(self, fid, snapshot): ...
    def fault_history(self, start=None, end=None, limit=100, offset=0): ...
    def sync_faults(self,scope,active,stamp,gap=False): ...
    def end(self, uid): ...

class ReadOnlyRepository:
    """Expose only historical query operations; server account must also be SELECT-only."""
    def __init__(self,store):self._store=store
    def history(self):return self._store.history()
    def report_history(self,filters):return self._store.report_history(filters)
    def detail(self,uid):return self._store.detail(uid)
    def close(self):self._store.close()

def open_storage(path: Path, backend: str, *, read_only=False, rollover_mb=1024):
    if type(rollover_mb) is not int or not 1<=rollover_mb<=102400:
        raise ValueError("Invalid rollover size")
    limit=rollover_mb*1024**2
    if backend=="sqlite":
        from .store import Store
        store=Store(path,rollover_bytes=limit,read_only=read_only)
    else:
        from .relational import RelationalStore
        from .connection import connection_url
        url=connection_url(backend,read_only=read_only)
        try:store=RelationalStore(url,read_only=read_only,rollover_bytes=limit)
        except Exception:
            raise RuntimeError("Selected database unavailable; check driver, permissions and connection") from None
    return ReadOnlyRepository(store) if read_only else store
