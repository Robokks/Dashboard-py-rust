"""Project-local display descriptions. Never execute or modify PLC sequence logic."""
import json
import re
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile
from uuid import uuid4
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

LIMIT = 4 * 1024 * 1024
SHEETS = {"Sequence": "steps", "Interlock": "interlocks"}
HEADERS = ("ID", "Description")


def validate(value):
    if not isinstance(value, dict) or set(value) != set(SHEETS.values()):
        raise ValueError("Expected Sequence and Interlock descriptions")
    result = {}
    for key, entries in value.items():
        if not isinstance(entries, dict) or len(entries) > 10000:
            raise ValueError("Invalid ID table")
        clean = {}
        for ident, label in entries.items():
            ident = str(ident)
            if not re.fullmatch(r"(?:0|[1-9][0-9]{0,4})", ident) or int(ident) > 65535:
                raise ValueError("ID must be an integer from 0 to 65535")
            if not isinstance(label, str) or not label.strip() or len(label.strip()) > 256 or any(ord(c) < 32 for c in label):
                raise ValueError("Description must contain 1–256 printable characters")
            clean[ident] = label.strip()
        result[key] = dict(sorted(clean.items(), key=lambda item: int(item[0])))
    return result


def read(path, defaults):
    return validate(json.loads(path.read_text(encoding="utf-8"))) if path.exists() else validate(defaults)


def save(path, value):
    value = validate(value)
    temp = path.with_name("." + path.name + "." + uuid4().hex)
    try:
        temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return value


def export_xlsx(value):
    value = validate(value)
    book = Workbook()
    book.remove(book.active)
    for sheet, key in SHEETS.items():
        ws = book.create_sheet(sheet)
        ws.append(HEADERS)
        for ident, label in value[key].items():
            ws.append((int(ident), label))
            ws.cell(ws.max_row, 2).data_type = "s"
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for cell in ws[1]:
            cell.font = Font(bold=True)
        ws.column_dimensions["A"].width = 15
        ws.column_dimensions["B"].width = 75
    out = BytesIO()
    book.save(out)
    book.close()
    return out.getvalue()


def import_xlsx(data):
    if len(data) > LIMIT:
        raise ValueError("Workbook exceeds 4 MB")
    with ZipFile(BytesIO(data)) as archive:
        if len(archive.infolist()) > 100 or sum(i.file_size for i in archive.infolist()) > 32 * 1024 * 1024:
            raise ValueError("Workbook expansion limit exceeded")
    book = load_workbook(BytesIO(data), read_only=True, data_only=False, keep_links=False)
    result = {}
    try:
        if set(book.sheetnames) != set(SHEETS):
            raise ValueError("Use the exported workbook with Sequence and Interlock sheets")
        for sheet, key in SHEETS.items():
            ws = book[sheet]
            if ws.max_column != 2 or not ws.max_row or ws.max_row > 10001:
                raise ValueError("Invalid worksheet dimensions: " + sheet)
            rows = ws.iter_rows()
            if tuple(c.value for c in next(rows, ())) != HEADERS:
                raise ValueError("Expected ID and Description headers: " + sheet)
            entries = {}
            for row in rows:
                if all(c.value is None for c in row):
                    continue
                if any(c.data_type == "f" for c in row):
                    raise ValueError("Formula cells are not allowed")
                ident, label = (c.value for c in row)
                if type(ident) is not int and not isinstance(ident, str):
                    raise ValueError("Invalid ID in " + sheet)
                ident = str(ident)
                if ident in entries:
                    raise ValueError("Duplicate ID " + ident + " in " + sheet)
                entries[ident] = label
            result[key] = entries
        return validate(result)
    finally:
        book.close()
