"""Track actual connection closure without relying on CPython GC or Windows."""
import sqlite3
import pytest
from desktop.store import Store
from desktop.logger_journal import RecordingJournal
from desktop.logger_shared.recorder import read_session, export_csv, index_recording
from desktop.log_recovery import journal_batches

@pytest.fixture
def handles(monkeypatch):
    original = sqlite3.connect
    opened = []
    class Tracked(sqlite3.Connection):
        def close(self):
            super().close()
            self.closed = True
    def connect(*args, **kwargs):
        db = original(*args, **kwargs, factory=Tracked)
        db.closed = False
        opened.append(db)
        return db
    monkeypatch.setattr(sqlite3, "connect", connect)
    yield opened
    for db in opened:
        if not db.closed:
            db.close()

def test_report_read_releases_shard_immediately(tmp_path, handles):
    store = Store(tmp_path/"master.sqlite", year=lambda: 2026)
    try:
        uid = store.register("r", "123", "P", "M")["id"]
        store.report("p", uid, {"speed": 10})
        for _ in range(20):
            assert store.detail(uid)["report"] == [{"speed": 10}]
            assert all(db.closed for db in handles[1:])
        path = tmp_path/"general_performance_1_2026.sqlite"
        moved = path.with_suffix(".renamed")
        path.rename(moved)
        moved.rename(path)
        with sqlite3.connect(path) as db:
            db.execute("UPDATE report SET payload = ?", ("not-json",))
        db.close()
        with pytest.raises(ValueError):
            store.detail(uid)
        assert all(db.closed for db in handles[1:])
    finally:
        store.close()
    assert all(db.closed for db in handles)

def test_journal_read_export_index_recovery_close(tmp_path, handles):
    path = tmp_path/"journal.sqlite"
    journal = RecordingJournal(path, ("speed",), {"kind":"regular"})
    journal.append([(100.0, 12.0)])
    journal.close()
    assert read_session(path)["samples"][0]["value"] == 12.0
    assert export_csv(path, tmp_path/"samples.csv") == 1
    assert index_recording(path)
    assert list(journal_batches(path, ("speed",)))[0][1] == [(100.0, 12.0)]
    assert all(db.closed for db in handles)
    path.rename(path.with_suffix(".renamed"))
