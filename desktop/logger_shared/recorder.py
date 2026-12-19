"""Phase 4: SQLite session logging with quality, timestamps, events, metadata.

SQLite is the reliable baseline; optional TDMS/HDF5 backends are future work.
No silent overwrite: all failed writes raise and the caller handles the fault.
"""
from __future__ import annotations

import csv
import json
import sqlite3
import threading
import uuid
from collections import deque
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .core import Channel, Quality, Sample


def _utcstamp() -> str:
    return datetime.now(timezone.utc).isoformat()


_float_repr = float.__repr__
_int_repr = int.__repr__


def _value_json(value: Any) -> str:
    """json.dumps(value, allow_nan=False), with a fast path for the common scalar types.
    json encodes floats with float.__repr__ and ints with int.__repr__, so the output is
    identical; non-finite floats still raise ValueError."""
    kind = type(value)
    if kind is float:
        if value != value or value in (_INF, -_INF):
            raise ValueError('Out of range float values are not JSON compliant')
        return _float_repr(value)
    if kind is int:
        return _int_repr(value)
    if kind is bool:
        return 'true' if value else 'false'
    return json.dumps(value, allow_nan=False)


_INF = float('inf')


class SQLiteRecorder:
    def __init__(self, file: str | Path, channels: list[Channel], metadata: dict[str, Any] | None = None):
        self.path = Path(file)
        self.channels = {ch.id: ch for ch in channels}
        if len(self.channels) != len(channels):
            raise ValueError('Duplicate channel ID')
        self.metadata = metadata or {}
        json.dumps(self.metadata, allow_nan=False)
        self._conn: sqlite3.Connection | None = None
        self._lock = threading.RLock()
        self.session_id: str | None = None
        self._seq: dict[str, int] = {}

    @property
    def running(self) -> bool:
        return self.session_id is not None

    def start(self) -> str:
        with self._lock:
            if self.running: raise RuntimeError('Already recording')
            self.path.parent.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(self.path, timeout=5, check_same_thread=False)
            try:
                db.execute('PRAGMA journal_mode=WAL')
                db.execute('CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, start_time TEXT NOT NULL, end_time TEXT, metadata TEXT NOT NULL)')
                db.execute('CREATE TABLE IF NOT EXISTS channels (session_id TEXT NOT NULL, channel_id TEXT NOT NULL, name TEXT NOT NULL, unit TEXT NOT NULL, kind TEXT NOT NULL, PRIMARY KEY(session_id,channel_id))')
                # No channel-ordered key while recording: inserting each tick into a
                # (session, channel, sequence) B-tree touches a page per channel and made the
                # commit ~5x slower (5000 tags x 10 Hz did not keep up).  Rows go in time order;
                # append() enforces per-channel increasing sequences, and index_recording()
                # builds the unique channel index in one bulk pass once the part is closed.
                db.execute('CREATE TABLE IF NOT EXISTS samples (session_id TEXT NOT NULL, channel_id TEXT NOT NULL, sequence INTEGER NOT NULL, timestamp TEXT NOT NULL, quality TEXT NOT NULL, value_json TEXT)')
                db.execute('CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, timestamp TEXT NOT NULL, event_type TEXT NOT NULL, details TEXT NOT NULL)')
                db.execute('CREATE INDEX IF NOT EXISTS idx_samples_time ON samples(session_id,timestamp)')
                sid = str(uuid.uuid4())
                with db:
                    db.execute('INSERT INTO sessions VALUES (?,?,?,?)', (sid,_utcstamp(),None,json.dumps(self.metadata,allow_nan=False)))
                    db.executemany('INSERT INTO channels VALUES (?,?,?,?,?)',[(sid,c.id,c.name,c.unit,c.kind) for c in self.channels.values()])
                self._conn=db; self.session_id=sid; self._seq={}
                return sid
            except BaseException:
                db.close()
                raise

    def append(self, samples: list[Sample] | tuple[Sample, ...]) -> int:
        with self._lock:
            if not self.running or self._conn is None:raise RuntimeError('Recording is not active')
            if not samples:return 0
            future=dict(self._seq)
            rows=[]
            sid=self.session_id;known=self.channels
            stamps:dict[datetime,str]={}   # one tick's samples mostly share a timestamp
            for sample in samples:
                channel_id=sample.channel_id
                if channel_id not in known:
                    raise ValueError(f'Unconfigured recording channel: {channel_id}')
                if sample.sequence <= future.get(channel_id,0):
                    raise ValueError('Nonincreasing recording sequence')
                future[channel_id]=sample.sequence
                stamp=stamps.get(sample.timestamp)
                if stamp is None:stamp=stamps[sample.timestamp]=sample.timestamp.isoformat()
                rows.append((sid,channel_id,sample.sequence,stamp,
                             sample.quality.value,_value_json(sample.value)))
            with self._conn:
                self._conn.executemany('INSERT INTO samples VALUES (?,?,?,?,?,?)',rows)
            self._seq=future
            return len(rows)

    def event(self, event_type: str, details: dict | None = None, timestamp: datetime | None = None) -> None:
        with self._lock:
            if not self.running or self._conn is None:raise RuntimeError('Recording is not active')
            if not event_type:raise ValueError('Event type required')
            stamp=timestamp or datetime.now(timezone.utc)
            data=json.dumps(details or {},allow_nan=False)
            with self._conn:
                self._conn.execute('INSERT INTO events(session_id,timestamp,event_type,details) VALUES(?,?,?,?)',
                                   (self.session_id,stamp.isoformat(),event_type,data))

    def stop(self) -> None:
        with self._lock:
            if self._conn is None:return
            try:
                if self.session_id is not None:
                    with self._conn:
                        self._conn.execute('UPDATE sessions SET end_time=? WHERE id=?',(_utcstamp(),self.session_id))
            finally:
                self._conn.close();self._conn=None;self.session_id=None

    def __enter__(self):
        self.start();return self

    def __exit__(self,*_):
        self.stop()


CHANNEL_INDEX = 'idx_samples_channel'


def index_recording(file: str | Path) -> bool:
    """Build the unique (session, channel, sequence) index of a closed recording part.

    Recording skips it for write speed (see SQLiteRecorder.start); per-channel readers
    (viewer, exporters) work without it, only slower.  Idempotent; returns True when the
    index was created now.  Files from older versions carry the same key as their
    primary key and are left alone.
    """
    path = Path(file)
    if not path.is_file():
        raise ValueError('Recording file not found')
    with closing(sqlite3.connect(path, timeout=30)) as db, db:
        has_key = any(row[1] == 'sequence' and row[5] for row in db.execute('PRAGMA table_info(samples)'))  # old PK
        if has_key or db.execute("SELECT 1 FROM sqlite_master WHERE type='index' AND name=?", (CHANNEL_INDEX,)).fetchone():
            return False
        db.execute(f'CREATE UNIQUE INDEX {CHANNEL_INDEX} ON samples(session_id,channel_id,sequence)')
    return True


def read_session(file: str | Path, session_id: str | None = None) -> dict[str, Any]:
    if not Path(file).is_file():
        raise ValueError('Recording file not found')
    uri=Path(file).resolve().as_uri()+'?mode=ro'
    with closing(sqlite3.connect(uri,uri=True)) as db:
        db.row_factory=sqlite3.Row
        if session_id:
            row=db.execute('SELECT * FROM sessions WHERE id=?',(session_id,)).fetchone()
        else:
            row=db.execute('SELECT * FROM sessions ORDER BY start_time DESC LIMIT 1').fetchone()
        if row is None:raise ValueError('Recording session not found')
        sid=row['id']
        samples=[{'channel_id':r['channel_id'],'sequence':r['sequence'],'timestamp':r['timestamp'],
                  'quality':r['quality'],'value':json.loads(r['value_json'])} for r in db.execute(
                   'SELECT * FROM samples WHERE session_id=? ORDER BY timestamp,channel_id,sequence',(sid,))]
        events=[{'timestamp':r['timestamp'],'event_type':r['event_type'],'details':json.loads(r['details'])}
                for r in db.execute('SELECT * FROM events WHERE session_id=? ORDER BY id',(sid,))]
        return {'id':sid,'start_time':row['start_time'],'end_time':row['end_time'],
                'metadata':json.loads(row['metadata']),'samples':samples,'events':events}


def _csv_safe_cell(value: Any) -> Any:
    """Escape spreadsheet formula operators in untrusted string fields.

    Keep numeric values numeric; CSV quoting alone does not prevent formula
    execution in common spreadsheet applications.
    """
    if isinstance(value, str) and value.lstrip(' \t\r\n\ufeff').startswith(('=', '+', '-', '@')):
        return "'" + value
    return value


def export_csv(file: str | Path, output: str | Path, session_id: str | None = None) -> int:
    """Stream rows to CSV without loading an entire recording into memory.

    A spreadsheet-safe text representation is written for untrusted strings.
    The JSON sidecar retains session metadata and events.
    """
    if not Path(file).is_file():
        raise ValueError('Recording file not found')
    uri=Path(file).resolve().as_uri()+'?mode=ro'
    output=Path(output)
    output.parent.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(uri,uri=True)) as db:
        db.row_factory=sqlite3.Row
        if session_id:
            row=db.execute('SELECT * FROM sessions WHERE id=?',(session_id,)).fetchone()
        else:
            row=db.execute('SELECT * FROM sessions ORDER BY start_time DESC LIMIT 1').fetchone()
        if row is None:
            raise ValueError('Recording session not found')
        sid=row['id']
        count=0
        with output.open('w',newline='',encoding='utf-8') as f:
            writer=csv.writer(f)
            writer.writerow(['timestamp','channel_id','sequence','quality','value'])
            for sample in db.execute('SELECT timestamp,channel_id,sequence,quality,value_json '
                                     'FROM samples WHERE session_id=? ORDER BY timestamp,channel_id,sequence',(sid,)):
                value=json.loads(sample['value_json'])
                writer.writerow([_csv_safe_cell(sample['timestamp']),_csv_safe_cell(sample['channel_id']),
                                 sample['sequence'],sample['quality'],_csv_safe_cell(value)])
                count+=1
        events=[{'timestamp':e['timestamp'],'event_type':e['event_type'],'details':json.loads(e['details'])}
                for e in db.execute('SELECT timestamp,event_type,details FROM events WHERE session_id=? ORDER BY id',(sid,))]
        metadata={'id':sid,'start_time':row['start_time'],'end_time':row['end_time'],
                  'metadata':json.loads(row['metadata']),'events':events}
        output.with_suffix(output.suffix+'.metadata.json').write_text(json.dumps(metadata,indent=2),encoding='utf-8')
        return count


class PretriggerBuffer:
    """Bounded pretrigger sample history, kept in time order.

    A late sample (timestamp older than the newest one) is re-sorted into its
    place. A late sample that already falls outside the time window is
    discarded, since the window would evict it immediately anyway.
    """
    def __init__(self, seconds: float, max_samples: int = 100000):
        if not 0 < seconds <= 3600 or not 1 <= max_samples <= 5000000:
            raise ValueError('Invalid pretrigger capacity')
        self.seconds=seconds
        self._items=deque(maxlen=max_samples)
        self.late_inserted=0
        self.late_dropped=0

    def append(self,sample:Sample) -> None:
        items=self._items
        if not items or sample.timestamp>=items[-1].timestamp:
            items.append(sample)
        else:
            newest=items[-1].timestamp
            if (newest-sample.timestamp).total_seconds()>self.seconds:
                self.late_dropped+=1
                return
            if len(items)==items.maxlen:
                if sample.timestamp<items[0].timestamp:
                    # Full buffer and older than everything kept: it would be the one evicted.
                    self.late_dropped+=1
                    return
                items.popleft()
            # Late samples are normally only a few positions behind: scan from the end.
            index=len(items)
            while index>0 and items[index-1].timestamp>sample.timestamp:
                index-=1
            items.insert(index,sample)
            self.late_inserted+=1
        newest=items[-1].timestamp
        while items and (newest-items[0].timestamp).total_seconds()>self.seconds:
            items.popleft()

    def snapshot(self) -> tuple[Sample,...]:
        return tuple(self._items)
