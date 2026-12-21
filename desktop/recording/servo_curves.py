"""Read-only JP-S2 drive sampling curves for an individual press report."""
import csv
import math
import os
import re
from pathlib import Path

MAX_FILE_BYTES = 128 * 1024 * 1024
MAX_SAMPLES = 100_000
FOLDERS = {"lh": "LH servo Press", "rh": "RH servo Press"}


def documents_folder():
    """Resolve the current user's Documents, including Windows redirection."""
    if os.name == "nt":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as key:
                value, _ = winreg.QueryValueEx(key, "Personal")
            return Path(os.path.expandvars(value))
        except OSError:
            pass
    return Path.home() / "Documents"


def _rows(stream, serial, repeat):
    """A sampling-only block can inherit serial metadata from the preceding run."""
    reader = iter(csv.reader(stream))
    current_serial = None
    counter = count = None
    for row in reader:
        if not row:
            continue
        row = [v.strip() for v in row]
        if row[0] == "Workpiece Serial Number":
            current_serial = row[1] if len(row) == 2 else None
            counter = count = None
        elif row[0] == "Counter" and len(row) == 2:
            counter = int(row[1]) if row[1].isdigit() else None
            count = None
        elif row[0] == "Number of Sampling Data" and len(row) == 2:
            count = int(row[1]) if row[1].isdigit() else None
        elif row == ["Position", "Load"]:
            wanted = current_serial == serial and counter == repeat
            counter = None
            if not wanted:
                continue
            if count is None or not 1 <= count <= MAX_SAMPLES:
                raise ValueError("Invalid sampling count")
            if next(reader, None) != ["[mm]", "[N]"]:
                raise ValueError("Unexpected sampling units")
            points = []
            for _ in range(count):
                pair = next(reader, None)
                if pair is None or len(pair) != 2:
                    raise ValueError("Incomplete sampling block")
                x, y = map(float, pair)
                if not (math.isfinite(x) and math.isfinite(y)):
                    raise ValueError("Invalid sampling value")
                points.append([x, y])
            yield points


def _side(root, side, serial, repeat):
    folder = root / FOLDERS[side]
    # Accept the drive filename and Windows duplicate-download suffixes only.
    pattern = re.compile(re.escape(serial) + r"(?:\s*\(\d+\))?\.csv", re.I)
    try:
        files = [p for p in folder.iterdir() if pattern.fullmatch(p.name) and p.is_file()]
    except FileNotFoundError:
        return {"status": "Drive folder not found", "points": []}
    except OSError:
        return {"status": "Drive folder unavailable", "points": []}
    if not files:
        return {"status": "Serial CSV not found", "points": []}
    match = None
    try:
        for path in files:
            if path.stat().st_size > MAX_FILE_BYTES:
                raise ValueError("Drive file too large")
            with path.open("r", encoding="utf-8-sig", newline="") as stream:
                for points in _rows(stream, serial, repeat):
                    if match is not None and points != match:
                        return {"status": "Multiple different curves for this counter", "points": []}
                    match = points
    except (OSError, UnicodeError, ValueError, csv.Error):
        return {"status": "Drive CSV incomplete or unreadable", "points": []}
    if match is None:
        return {"status": "No matching drive counter", "points": []}
    return {"status": "Available", "points": match}


def report_curves(general, root=None):
    """Only exact serial and repeat/counter matches; never substitute a nearby run."""
    serial, repeat = general.get("serial"), general.get("repeat_no")
    # Serial is a database value; never permit directory traversal or glob syntax.
    if (not isinstance(serial, str) or not serial or len(serial) > 200
            or any(c in serial for c in '/\\<>:"|?*') or serial in (".", "..")
            or any(ord(c) < 32 for c in serial)
            or type(repeat) is not int or repeat < 0):
        return {side: {"status": "No valid serial/repeat", "points": []} for side in FOLDERS}
    root = Path(root) if root is not None else documents_folder()
    return {side: _side(root, side, serial, repeat) for side in FOLDERS}


def demo_curves(row):
    """Synthetic press strokes for isolated demo reports, not drive measurements."""
    result = {}
    for side in FOLDERS:
        end_x = row.get(side + "_press_position")
        end_y = row.get(side + "_press_load")
        if not row.get("datalog_received") or end_x is None or end_y is None:
            result[side] = {"status": "No demo sampling data", "points": []}
            continue
        # Approach with a small negative baseline, then a rising compression
        # load near contact. Finish at the demo report's recorded endpoint.
        n = 960
        phase = sum(ord(c) for c in str(row.get("id", ""))) + (0 if side == "lh" else 19)
        travel = 9.6
        contact = .88
        points = []
        for i in range(n):
            t = i / (n - 1)
            x = end_x - travel * (1 - t)
            compression = max(0.0, (t - contact) / (1 - contact))
            baseline = (-220 + 65 * math.sin(35 * t + phase)) * (1 - compression)
            y = baseline + end_y * compression ** 1.8
            points.append([round(x, 3), round(y, 2)])
        points[-1] = [end_x, end_y]
        result[side] = {"status": "Synthetic demo data", "points": points}
    return result


def demo_report_curves(uid):
    """Resolve only an isolated demo ID; never fall back to production data."""
    if not re.fullmatch(r"demo-(?:0|[1-9][0-9]{0,2})", uid):
        return None
    from .press_reports import demo_rows
    serial = f"DEMO-{int(uid[5:]) + 1:04}"
    row = next((r for r in demo_rows({"serial": serial}) if r["id"] == uid), None)
    return demo_curves(row) if row is not None else None
