"""Database backend boundary, independent of PLC transport."""
from typing import Protocol
from pathlib import Path
import os

class Storage(Protocol):
    def register(self, key, serial, part, model): ...
    def report(self, key, test_id, snapshot): ...
    def fault(self, fid, snapshot): ...
    def end(self, uid): ...
    def history(self): ...
    def detail(self, uid): ...
    def close(self): ...

def open_storage(path: Path, backend: str) -> Storage:
    """Select explicitly; never silently fall back on connection failure."""
    if backend == "sqlite":
        from desktop.store import Store
        return Store(path)
    if backend not in {"mysql","mssql"}:
        raise ValueError("Unsupported database backend")
    from sqlalchemy.engine import make_url
    from .relational import RelationalStore
    url = os.getenv("DASHBOARD_DATABASE_URL")
    if not url:
        raise ValueError("Remote database URL must be configured securely")
    parsed = make_url(url)
    expected = {"mysql":"mysql+pymysql", "mssql":"mssql+pyodbc"}[backend]
    if parsed.drivername != expected:
        raise ValueError("Database URL driver does not match selected backend")
    try:
        return RelationalStore(parsed)
    except Exception:
        # Avoid disclosing credentials or connection details in startup diagnostics.
        raise RuntimeError("Selected database unavailable; check driver, permissions and connection") from None
