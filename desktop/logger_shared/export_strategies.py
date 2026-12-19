"""Export strategies that convert a finished SQLite journal part into a target format.

SQLite stays the crash-safe journal.  Each strategy reads one finished part
(read-only) and writes the target file next to it.  Third-party writers are
imported lazily, and :func:`python_logger.writers.require_writer` is checked
first, so a missing dependency yields an actionable error instead of an
ImportError.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterator

from .recorder import export_csv
from .writers import require_writer

SUFFIXES = {"csv": ".csv", "tdms": ".tdms", "parquet": ".parquet", "hdf5": ".h5"}


def _connect(source: Path) -> sqlite3.Connection:
    if not source.is_file():
        raise ValueError(f"Recording file not found: {source}")
    db = sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def _session(db: sqlite3.Connection) -> sqlite3.Row:
    row = db.execute("SELECT * FROM sessions ORDER BY start_time DESC LIMIT 1").fetchone()
    if row is None:
        raise ValueError("Recording session not found")
    return row


def _channels(db: sqlite3.Connection, sid: str) -> list[sqlite3.Row]:
    return list(db.execute("SELECT channel_id,name,unit,kind FROM channels WHERE session_id=? ORDER BY channel_id", (sid,)))


def _samples(db: sqlite3.Connection, sid: str, channel_id: str) -> Iterator[sqlite3.Row]:
    return db.execute("SELECT sequence,timestamp,quality,value_json FROM samples WHERE session_id=? AND channel_id=? "
                      "ORDER BY sequence", (sid, channel_id))


def _numeric(value: Any) -> float:
    if type(value) in (int, float, bool):
        return float(value)
    return float("nan")


def _epoch(stamp: str) -> float:
    return datetime.fromisoformat(stamp).timestamp()


def target_path(source: str | Path, writer: str) -> Path:
    if writer not in SUFFIXES:
        raise ValueError(f"No export strategy for writer {writer!r}")
    return Path(source).with_suffix(SUFFIXES[writer])


def _export_csv(source: Path, output: Path) -> int:
    return export_csv(source, output)


def _export_tdms(source: Path, output: Path) -> int:
    from nptdms import ChannelObject, GroupObject, RootObject, TdmsWriter  # type: ignore
    import numpy as np  # nptdms depends on numpy
    count = 0
    with _connect(source) as db:
        session = _session(db); sid = session["id"]
        root = RootObject(properties={"session_id": sid, "start_time": session["start_time"],
                                      "end_time": session["end_time"] or "",
                                      "metadata": session["metadata"]})
        group = GroupObject("samples")
        objects: list[Any] = [root, group]
        for channel in _channels(db, sid):
            rows = list(_samples(db, sid, channel["channel_id"]))
            values = np.array([_numeric(json.loads(r["value_json"])) for r in rows], dtype=np.float64)
            stamps = np.array([_epoch(r["timestamp"]) for r in rows], dtype=np.float64)
            props = {"name": channel["name"], "unit_string": channel["unit"], "kind": channel["kind"]}
            objects.append(ChannelObject("samples", channel["channel_id"], values, properties=props))
            objects.append(ChannelObject("timestamps", channel["channel_id"], stamps,
                                         properties={"unit_string": "s since epoch"}))
            count += len(rows)
        objects.insert(2, GroupObject("timestamps"))
        with TdmsWriter(str(output)) as writer:
            writer.write_segment(objects)
    return count


def _export_parquet(source: Path, output: Path) -> int:
    import pyarrow as pa  # type: ignore
    import pyarrow.parquet as pq  # type: ignore
    columns: dict[str, list[Any]] = {"timestamp": [], "channel_id": [], "sequence": [], "quality": [],
                                     "value": [], "value_text": []}
    with _connect(source) as db:
        session = _session(db); sid = session["id"]
        for row in db.execute("SELECT timestamp,channel_id,sequence,quality,value_json FROM samples "
                              "WHERE session_id=? ORDER BY timestamp,channel_id,sequence", (sid,)):
            value = json.loads(row["value_json"])
            columns["timestamp"].append(datetime.fromisoformat(row["timestamp"]))
            columns["channel_id"].append(row["channel_id"]); columns["sequence"].append(row["sequence"])
            columns["quality"].append(row["quality"]); columns["value"].append(_numeric(value))
            columns["value_text"].append(value if isinstance(value, str) else None)
        meta = {b"session_id": sid.encode(), b"metadata": session["metadata"].encode()}
    table = pa.table(columns).replace_schema_metadata(meta)
    pq.write_table(table, output)
    return len(columns["sequence"])


def _export_hdf5(source: Path, output: Path) -> int:
    import h5py  # type: ignore
    import numpy as np
    count = 0
    with _connect(source) as db, h5py.File(output, "w") as h5:
        session = _session(db); sid = session["id"]
        h5.attrs["session_id"] = sid; h5.attrs["start_time"] = session["start_time"]
        h5.attrs["end_time"] = session["end_time"] or ""; h5.attrs["metadata"] = session["metadata"]
        for channel in _channels(db, sid):
            rows = list(_samples(db, sid, channel["channel_id"]))
            group = h5.create_group(channel["channel_id"].replace("/", "_"))
            group.attrs["channel_id"] = channel["channel_id"]; group.attrs["name"] = channel["name"]
            group.attrs["unit"] = channel["unit"]; group.attrs["kind"] = channel["kind"]
            group.create_dataset("value", data=np.array([_numeric(json.loads(r["value_json"])) for r in rows], dtype="f8"))
            group.create_dataset("timestamp", data=np.array([_epoch(r["timestamp"]) for r in rows], dtype="f8"))
            group.create_dataset("sequence", data=np.array([r["sequence"] for r in rows], dtype="i8"))
            count += len(rows)
    return count


STRATEGIES: dict[str, Callable[[Path, Path], int]] = {
    "csv": _export_csv, "tdms": _export_tdms, "parquet": _export_parquet, "hdf5": _export_hdf5,
}


def export_recording(source: str | Path, writer: str) -> Path | None:
    """Convert a finished SQLite part to *writer*'s format.

    Returns the written path, or ``None`` for ``sqlite`` (the journal itself is
    the deliverable).  Raises ``ValueError`` when the writer is unavailable.
    """
    require_writer(writer)
    if writer == "sqlite":
        return None
    source = Path(source); output = target_path(source, writer)
    temporary = output.with_name(output.name + ".partial")
    try:
        STRATEGIES[writer](source, temporary)
        if writer == "csv":
            sidecar = temporary.with_suffix(temporary.suffix + ".metadata.json")
            if sidecar.exists():
                sidecar.replace(output.with_suffix(output.suffix + ".metadata.json"))
        temporary.replace(output)
    finally:
        if temporary.exists():
            temporary.unlink()
    return output
