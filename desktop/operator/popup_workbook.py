"""Read Popup_Master workbooks and their single-table CSV equivalent."""
import csv
import re
from io import BytesIO, StringIO
from pathlib import Path
from zipfile import ZipFile

import xlrd
from openpyxl import load_workbook

from .popup_config import PLC_ADDRESS, flag, integer, normalize_popups

MAX_BYTES = 4 * 1024 * 1024
MAX_ROWS = 10000
MAX_COLUMNS = 64

# The first spelling is the CSV template header. Workbook headings are case/space independent.
COLUMNS = {
    "record": ("Record type", "Row type", "Record"),
    "id": ("Popup ID", "ID", "Popup number"),
    "order": ("Order", "Display order"),
    "trigger": ("Trigger type", "Trigger", "Trigger method"),
    "value": ("Trigger value",),
    "title": ("Title", "Popup title"),
    "enabled": ("Enable", "Enabled", "Popup enable"),
    "popup_type": ("Popup type",),
    "width_px": ("Popup width (px)", "Width px", "Popup width", "Width"),
    "height_px": ("Popup height (px)", "Height px", "Popup height", "Height"),
    "message": ("Message", "Instruction message"),
    "image_enabled": ("Image enable", "Image enabled"),
    "image_path": ("Image path", "Image location"),
    "buttons_enabled": ("Button enable", "Buttons enabled", "Button enabled"),
    "ack_required": ("ACK required", "Acknowledgement required"),
    "obsolete_close": ("Close on response",),
    "content_type": ("Content type",),
    "payload": ("Text / File location", "Text", "Text or file location", "File location", "TextOrPath"),
    "path": ("Media location", "Media path", "File path"),
    "blink": ("Blink", "Blink enable", "Blink enabled"),
    "blink_ms": ("Blink interval", "Blink interval ms", "Blink ms", "Interval", "Interval ms"),
    "font_size": ("Font size", "Font size px", "Font"),
    "text_align": ("Text alignment", "Horizontal alignment", "Text align"),
    "vertical_align": ("Vertical alignment", "Vertical align"),
    "color": ("Text colour", "Text color", "Colour", "Color"),
    "background": ("Background colour", "Background color", "Background"),
    "blink_background": ("Blink background colour", "Blink background color", "Blink background"),
    "autoplay": ("Video autoplay", "Autoplay"),
    "loop": ("Video loop", "Loop"),
    "audio": ("Audio enable", "Audio enabled", "Audio"),
    "tag": ("Telegram tag", "Tag", "Tag name", "Tag key"),
    "alias": ("Alias name", "Alias", "Parameter name"),
    "unit": ("Unit", "Units"),
    "precision": ("Precision", "Decimals", "Decimal places"),
    "min": ("Min", "Minimum", "Minimum value"),
    "max": ("Max", "Maximum", "Maximum value"),
    "limits": ("Limits",),
    "label": ("Button", "Button name", "Button label", "Label"),
    "display_label": ("Display label", "Button display label"),
    "write": ("PLC write", "Write enabled", "PLC write enable"),
    "address": ("Address", "PLC address", "Write address"),
    "destination": ("Approved destination tag/address", "Approved destination", "Destination",
                    "Approved destination address", "Destination tag/address"),
    "destination_tag": ("Destination tag", "Approved destination tag"),
    "data_type": ("Type", "Data type", "Write type"),
    "write_value": ("Value", "Write value"),
}


def _key(value):
    return re.sub("[^a-z0-9]", "", str(value or "").lower())


HEADER = {_key(alias): key for key, aliases in COLUMNS.items() for alias in aliases}
SHEET = {
    "popupconfiguration": "popup", "popups": "popup", "popupmaster": "popup",
    "textandmediaconfiguration": "content", "textandmedia": "content", "content": "content",
    "liveparameterconfiguration": "parameter", "liveparameters": "parameter", "parameters": "parameter",
    "buttonconfiguration": "button", "popupbuttonconfiguration": "button", "buttons": "button",
}
MARKERS = {"popup": "trigger", "content": "content_type", "parameter": "tag", "button": "label"}
REQUIRED = {"popup": {"id", "trigger", "value", "title"}, "content": {"id", "content_type"},
            "parameter": {"id", "tag"}, "button": {"id", "label", "write"}}


def _populated(value):
    return value is not None and str(value).strip() != ""


def _records(sheet, rows, mixed=False):
    """Validate headings once and retain source coordinates for import errors."""
    numbered = enumerate(rows, 1)
    for _, values in numbered:
        if any(_populated(v) for v in values):
            break
    else:
        raise ValueError(f"{sheet}: empty worksheet")
    if len(values) > MAX_COLUMNS:
        raise ValueError(f"{sheet}: too many columns")
    kind = SHEET.get(_key(sheet))
    headers = []
    for value in values:
        if not _populated(value):
            headers.append(None)
            continue
        header_name = _key(value)
        key = HEADER.get(header_name)
        if header_name == "type" and kind == "content":
            key = "content_type"
        if key is None:
            raise ValueError(f"{sheet}: unknown column {value}")
        if key in headers:
            raise ValueError(f"{sheet}: duplicate column {value}")
        headers.append(key)
    if "id" not in headers:
        raise ValueError(f"{sheet}: missing Popup ID column")
    if not mixed:
        if not kind:
            candidates = [k for k, mark in MARKERS.items() if mark in headers]
            if len(candidates) != 1:
                raise ValueError(f"{sheet}: cannot identify popup worksheet")
            kind = candidates[0]
        missing = REQUIRED[kind].difference(headers)
        if missing:
            raise ValueError(f"{sheet}: missing {COLUMNS[sorted(missing)[0]][0]} column")
    for line, values in numbered:
        if line > MAX_ROWS+1:
            raise ValueError(f"{sheet}: too many rows")
        if not any(_populated(v) for v in values):
            continue
        location = f"{sheet} row {line}"
        if any(_populated(v) for v in values[len(headers):]):
            raise ValueError(f"{location}: too many values")
        if any(_populated(v) and h is None for h, v in zip(headers, values)):
            raise ValueError(f"{location}: data without a heading")
        row = {k: v for k, v in zip(headers, values) if k and _populated(v)}
        if any(isinstance(v, str) and v.lstrip().startswith("=") for v in row.values()):
            raise ValueError(f"{location}: formula cells are not supported")
        if not mixed:
            kinds = [kind]
        elif "record" in headers:
            record = _key(row.get("record"))
            if record not in MARKERS:
                raise ValueError(f"{location}: Record type must be Popup, Content, Parameter or Button")
            kinds = [record]
        else:
            kinds = [k for k, mark in MARKERS.items() if mark in row]
            if not kinds:
                raise ValueError(f"{location}: missing record type")
        for record in kinds:
            if record == "content" and "content_type" not in row and "data_type" in row:
                row = {**row, "content_type": row["data_type"]}
            missing = REQUIRED[record].difference(row)
            if missing:
                raise ValueError(f"{location}: missing {COLUMNS[sorted(missing)[0]][0]}")
            yield record, row, location


def _xlsx(data):
    with ZipFile(BytesIO(data)) as archive:
        files = archive.infolist()
        if len(files) > 128 or sum(i.file_size for i in files) > 32 * 1024 * 1024:
            raise ValueError("Workbook expansion limit exceeded")
    book = load_workbook(BytesIO(data), read_only=True, data_only=False, keep_links=False)
    try:
        if len(book.worksheets) > 12:
            raise ValueError("Too many popup worksheets")
        for sheet in book.worksheets:
            if (sheet.max_row or 0) > MAX_ROWS+1 or (sheet.max_column or 0) > MAX_COLUMNS:
                raise ValueError(f"{sheet.title}: worksheet dimensions exceed the import limit")
            def values():
                for cells in sheet.iter_rows():
                    if any(c.data_type in ("f", "e") for c in cells):
                        raise ValueError(f"{sheet.title}: formula and error cells are not supported")
                    yield [c.value for c in cells]
            yield from _records(sheet.title, values())
    finally:
        book.close()


def _xls(data):
    book = xlrd.open_workbook(file_contents=data, on_demand=True, ragged_rows=True)
    try:
        if book.nsheets > 12:
            raise ValueError("Too many popup worksheets")
        for name in book.sheet_names():
            sheet = book.sheet_by_name(name)
            if sheet.nrows > MAX_ROWS+1 or sheet.ncols > MAX_COLUMNS:
                raise ValueError(f"{name}: worksheet dimensions exceed the import limit")
            def values():
                for index in range(sheet.nrows):
                    row = []
                    for cell in sheet.row(index):
                        if cell.ctype in (xlrd.XL_CELL_ERROR, xlrd.XL_CELL_DATE):
                            raise ValueError(f"{name} row {index+1}: unexpected error or date cell")
                        value = cell.value
                        if cell.ctype == xlrd.XL_CELL_BOOLEAN:
                            value = bool(value)
                        elif cell.ctype == xlrd.XL_CELL_NUMBER and value.is_integer():
                            value = int(value)
                        row.append(value)
                    yield row
            yield from _records(name, values())
            book.unload_sheet(name)
    finally:
        book.release_resources()


def _definition(ident, row):
    trigger = {"popupid": "popup_id", "step": "step", "stepnumber": "step",
               "runningstep": "step", "runningstepnumber": "step"}.get(_key(row["trigger"]))
    if not trigger:
        raise ValueError("Trigger type must be Popup ID or Step")
    content = []
    if row.get("message"):
        content.append({"type": "text", "text": row["message"], **_styles(row)})
    if flag(row.get("image_enabled"), "Image enable", _populated(row.get("image_path"))):
        content.append({"type": "image", "path": row.get("image_path")})
    return {"id": ident, "trigger": trigger, "value": row["value"], "title": row["title"],
            "enabled": row.get("enabled"), "popup_type": row.get("popup_type"),
            "width_px": row.get("width_px"), "height_px": row.get("height_px"),
            "content": content, "parameters": [], "parameter_options": {}, "buttons": []}


def _styles(row):
    return {key: row[key] for key in ("blink", "blink_ms", "font_size", "text_align", "vertical_align", "color", "background", "blink_background",
                                       "autoplay", "loop", "audio") if key in row}


def _limits(row):
    if "limits" not in row:
        return {}
    if "min" in row or "max" in row:
        raise ValueError("Specify Limits or separate Min and Max columns")
    pair = str(row["limits"]).strip().removeprefix("[").removesuffix("]")
    values = re.split(r"\s*(?:,|\.\.|\bto\b|–)\s*", pair, flags=re.I)
    if len(values) != 2 or not all(values):
        raise ValueError("Limits must contain a minimum and maximum, such as 10..15")
    return dict(zip(("min", "max"), values))


def _button_destination(row):
    address, tag = row.get("address"), row.get("destination_tag")
    if "destination" in row:
        if address or tag:
            raise ValueError("Use one destination column for each button")
        destination = str(row["destination"]).strip()
        if PLC_ADDRESS.fullmatch(destination):
            address = destination
        else:
            tag = destination
    return {"address": address, "destination_tag": tag}


def _assemble(records):
    popups, flags, popup_order, children = {}, {}, {}, []
    for count, (kind, row, at) in enumerate(records, 1):
        if count > MAX_ROWS:
            raise ValueError("Popup catalog exceeds row limit")
        try:
            ident = integer(row["id"], "Popup ID", 1, 65535)
            order = integer(row["order"], "Order", 0, 2147483647) if "order" in row else float("inf")
            if kind == "popup":
                if ident in popups:
                    raise ValueError(f"Duplicate Popup ID {ident}")
                popups[ident] = _definition(ident, row)
                popup_order[ident] = order
                flags[ident] = (flag(row.get("buttons_enabled"), "Button enable", True),
                                flag(row.get("ack_required"), "ACK required", True))
            else:
                children.append((order, kind, ident, row, at))
        except ValueError as exc:
            raise ValueError(f"{at}: {exc}") from None
    # Each popup has separate content, parameter and button lists. Stable sorting keeps
    # tied and unnumbered entries in worksheet order within each of those lists.
    for _, kind, ident, row, at in sorted(children, key=lambda entry: entry[0]):
        if ident not in popups:
            raise ValueError(f"{at}: unknown Popup ID {ident}")
        popup = popups[ident]
        try:
            if kind == "content":
                popup["content"].append({"type": row["content_type"], "text": row.get("payload"),
                                         "path": row.get("path", row.get("payload")), **_styles(row)})
            elif kind == "parameter":
                tag = str(row["tag"]).strip()
                popup["parameters"].append(tag)
                options = {k: row[k] for k in ("alias", "unit", "precision", "min", "max") if k in row}
                popup["parameter_options"][tag] = {**options, **_limits(row)}
            else:
                buttons_enabled, ack_required = flags[ident]
                if not buttons_enabled:
                    continue
                write = flag(row["write"], "PLC write") and ack_required
                if write and ("data_type" not in row or "write_value" not in row):
                    raise ValueError("A PLC write needs a data type and write value")
                popup["buttons"].append({"label": row["label"], "write_enabled": write,
                                         "value": row.get("write_value"), "type": row.get("data_type"),
                                         "display_label": row.get("display_label"),
                                         **_button_destination(row)})
        except ValueError as exc:
            raise ValueError(f"{at}: {exc}") from None
    if not popups:
        raise ValueError("Popup master contains no popup definitions")
    return normalize_popups([popups[ident] for ident in sorted(popups, key=popup_order.get)])


def import_popups(data, filename):
    if len(data) > MAX_BYTES:
        raise ValueError("Popup workbook exceeds 4 MB")
    suffix = Path(filename).suffix.lower()
    if suffix == ".csv":
        return _assemble(_records("CSV", csv.reader(StringIO(data.decode("utf-8-sig")), strict=True), mixed=True))
    if suffix == ".xlsx":
        return _assemble(_xlsx(data))
    if suffix == ".xls":
        return _assemble(_xls(data))
    raise ValueError("Select an XLS, XLSX or CSV popup master")


def template_csv():
    columns = ["record", "id", "order", "trigger", "value", "title", "enabled", "popup_type", "width_px", "height_px",
               "content_type", "payload", "blink", "blink_ms", "font_size", "text_align", "vertical_align", "color", "background", "blink_background",
               "autoplay", "loop", "audio", "tag", "alias", "unit", "precision", "min", "max",
               "label", "write", "address", "data_type", "write_value"]
    rows = [
        {"record": "Popup", "trigger": "Popup ID", "value": 105, "title": "Component inspection",
         "enabled": "Yes", "popup_type": "Inspection"},
        {"record": "Content", "content_type": "Text", "payload": "Verify the component mounting",
         "blink": "Yes", "blink_ms": 500, "font_size": 22},
        {"record": "Parameter", "tag": "pressure", "alias": "Pressure", "unit": "bar", "precision": 2},
        {"record": "Button", "label": "OK", "write": "Yes", "address": "SIM.OK", "data_type": "BOOL", "write_value": "True"},
        {"record": "Button", "label": "Reject", "write": "Yes", "address": "SIM.REJECT", "data_type": "BOOL", "write_value": "True"},
    ]
    out = StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=columns)
    writer.writerow({key: COLUMNS[key][0] for key in columns})
    writer.writerows({"id": 105, **row} for row in rows)
    return out.getvalue().encode("utf-8-sig")

def export_popups(popups):
    """Export the saved master with stable order and all editable fields."""
    columns=["record","id","order","trigger","value","title","enabled","popup_type","width_px","height_px",
             "content_type","payload","blink","blink_ms","font_size","text_align","vertical_align","color","background","blink_background",
             "autoplay","loop","audio","tag","alias","unit","precision","min","max",
             "label","display_label","write","address","destination_tag","data_type","write_value"]
    rows=[]
    for i,p in enumerate(popups):
        rows.append(dict(record="Popup",id=p["id"],order=i,trigger=p["trigger"],value=p["value"],
                         title=p["title"],enabled=p["enabled"],popup_type=p["popup_type"],
                         width_px=p.get("width_px"),height_px=p.get("height_px")))
        for j,c in enumerate(p["content"]):
            rows.append(dict(record="Content",id=p["id"],order=j,content_type=c["type"],
                             payload=c["text"] if c["type"]=="text" else c["path"],
                             **{k:c.get(k, "") if k in ("blink_background", "text_align", "vertical_align") else c[k] for k in ("blink","blink_ms","font_size","text_align","vertical_align","color","background","blink_background","autoplay","loop","audio")}))
        for j,t in enumerate(p["parameters"]):
            rows.append(dict(record="Parameter",id=p["id"],order=j,tag=t,**p["parameter_options"].get(t,{})))
        for j,b in enumerate(p["buttons"]):
            rows.append(dict(record="Button",id=p["id"],order=j,label=b["label"],display_label=b.get("display_label",""),
                             write=b["write_enabled"],address=b["address"],destination_tag=b.get("destination_tag",""),
                             data_type=b["type"],write_value=b["value"]))
    if not rows:raise ValueError("No popup definitions to export")
    if len(rows)>MAX_ROWS:raise ValueError("Popup master exceeds the export row limit")
    # Refuse spreadsheet formula-like text rather than silently alter round-trip values.
    for row in rows:
        for v in row.values():
            if isinstance(v,str) and v.lstrip().startswith(("=","+","-","@")):
                raise ValueError("Export contains spreadsheet formula-like text; change that value before exporting CSV")
    out=StringIO(newline="")
    writer=csv.DictWriter(out,fieldnames=columns)
    writer.writerow({key:COLUMNS[key][0] for key in columns})
    writer.writerows(rows)
    data=out.getvalue().encode("utf-8-sig")
    if len(data)>MAX_BYTES:raise ValueError("Popup master exceeds the export size limit")
    return data
