"""Popup master schema, permitted simulator bindings and local media resolution."""
import math
import re
from itertools import chain
from pathlib import Path, PureWindowsPath

from ..plc.plc_transactions import encode

MEDIA_TYPES = {
    "image": {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".avif"},
    "video": {".mp4", ".webm", ".ogv", ".mov", ".m4v"},
}
TYPES = {
    "bool": "boolean", "boolean": "boolean", "int": "integer", "integer": "integer",
    "int16": "int16", "uint16": "uint16", "int32": "int32", "uint32": "uint32",
    "int64": "int64", "uint64": "uint64", "float": "real", "real": "real",
    "real32": "real32", "string": "string",
}
RESERVED_EVENTS = {"serial", "part", "model", "timestamp", "pc_ack", "fault_reset", "pc_heartbeat", "drive_program_no", "prg_no", "model_no"}
PLC_ADDRESS = re.compile(r"(?:SIM\.[A-Za-z0-9_.]+|[DM][0-9]{1,7})")
POPUP_TYPES = {"information", "image instruction", "confirmation", "inspection", "custom"}


def plain_text(value, field, limit=4096, required=False):
    value = "" if value is None else str(value).strip()
    if len(value) > limit or "\x00" in value or required and not value:
        raise ValueError(f"{field} is missing or too long")
    return value


def flag(value, field, default=False):
    if value in (None, ""):
        return default
    token = str(value).strip().lower()
    if token in ("true", "yes", "1", "on", "y"):
        return True
    if token in ("false", "no", "0", "off", "n"):
        return False
    raise ValueError(f"{field} must be Yes or No")


def integer(value, field, low, high):
    if type(value) is float and value.is_integer():
        value = int(value)
    if not re.fullmatch(r"[+-]?\d+", str(value).strip()):
        raise ValueError(f"{field} must be a whole number")
    value = int(value)
    if not low <= value <= high:
        raise ValueError(f"{field} must be between {low} and {high}")
    return value


def number(value, field):
    try:
        if isinstance(value, bool):
            raise ValueError()
        value = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{field} must be a finite number") from None
    if not math.isfinite(value):
        raise ValueError(f"{field} must be a finite number")
    return value


def media_path(value, kind):
    path = plain_text(value, "Media path", 1024, required=True)
    # No network shares, device paths, URL schemes, alternate streams or traversal.
    normal = path.replace("\\", "/")
    drive = bool(re.match(r"^[A-Za-z]:/", normal))
    rest = normal[2:] if drive else normal
    if (normal.startswith("//") or ":" in rest or ".." in normal.split("/")
            or re.search(r'[\x00-\x1f<>|?*"]', normal)
            or any(PureWindowsPath(part).is_reserved() for part in rest.split("/") if part)):
        raise ValueError("Use a local media file or a relative path inside the project data folder")
    if Path(normal).suffix.lower() not in MEDIA_TYPES[kind]:
        raise ValueError(f"Unsupported {kind} file extension")
    return path


def resolve_media(raw_path, kind, data_dir, frontend_dir):
    raw_path = media_path(raw_path, kind).replace("\\", "/")
    if raw_path.startswith("/assets/"):
        root = Path(frontend_dir).resolve()
        path = (root / raw_path.removeprefix("/assets/")).resolve()
    elif Path(raw_path).is_absolute():
        root = None
        path = Path(raw_path).resolve()
    else:
        root = Path(data_dir).resolve()
        path = (root / raw_path).resolve()
    if root is not None and not path.is_relative_to(root):
        raise ValueError("Media path escapes the configured folder")
    media_path(str(path), kind)
    return path


def _color(value):
    value = plain_text(value, "Text or background colour", 32)
    if value and not re.fullmatch(r"(?:#[0-9a-fA-F]{3}|#[0-9a-fA-F]{6}|[a-zA-Z]+)", value):
        raise ValueError("Use a colour name or a hexadecimal colour")
    return value


def _alignment(value, field, allowed, default):
    result = str(value or default).strip().lower()
    if result not in allowed:
        raise ValueError(f"{field} must be one of {', '.join(allowed)}")
    return result


def _content(item, popup_id, index):
    kind = plain_text(item.get("type"), "Content type").lower()
    if kind not in ("text", *MEDIA_TYPES):
        raise ValueError("Content type must be Text, Image or Video")
    result = {
        "type": kind, "text": "", "path": "",
        "blink": flag(item.get("blink"), "Blink"),
        "blink_ms": integer(item.get("blink_ms", 500), "Blink interval", 100, 60000),
        "font_size": integer(item.get("font_size", 18), "Font size", 8, 192),
        "color": _color(item.get("color")), "background": _color(item.get("background")),
        "blink_background": _color(item.get("blink_background")),
        "text_align": _alignment(item.get("text_align"), "Text alignment", ("left", "center", "right"), "left"),
        "vertical_align": _alignment(item.get("vertical_align"), "Vertical alignment", ("top", "center", "bottom"), "top"),
        "autoplay": flag(item.get("autoplay"), "Video autoplay"),
        "loop": flag(item.get("loop"), "Video loop"),
        "audio": flag(item.get("audio"), "Audio enable"),
    }
    if kind == "text":
        result["text"] = plain_text(item.get("text"), "Instruction text", required=True)
    else:
        result["path"] = media_path(item.get("path"), kind)
        result["url"] = f"/api/popup-media/{popup_id}/{index}"
    return result


def _button(item):
    label = plain_text(item.get("label"), "Button name", 100, required=True)
    address = plain_text(item.get("address"), "PLC address", 128)
    tag = plain_text(item.get("destination_tag"), "Destination tag", 128)
    enabled = flag(item.get("write_enabled"), "PLC write", default=bool(address or tag))
    result = {"label": label, "address": "", "value": None, "type": "", "write_enabled": enabled}
    if item.get("display_label"):
        result["display_label"] = plain_text(item["display_label"], "Button display label", 100)
    if not enabled:
        return result
    if (not address and not tag) or (address and not PLC_ADDRESS.fullmatch(address)):
        raise ValueError(f"{label}: invalid simulator destination address")
    if tag:
        result["destination_tag"] = tag
    value = item.get("value")
    legacy_type = {bool: "boolean", int: "integer", float: "real", str: "string"}.get(type(value), "")
    kind = TYPES.get(str(item.get("type") or legacy_type).strip().lower())
    if not kind or value is None or value == "":
        raise ValueError(f"{label}: a valid write type and value are required")
    if kind == "boolean":
        value = flag(value, "Boolean write value")
    elif kind.startswith(("int", "uint")):
        bits = int(kind.removeprefix("u").removeprefix("int")) if kind != "integer" else 32
        signed = not kind.startswith("uint")
        value = integer(value, "Integer write value", -(1 << (bits-1)) if signed else 0,
                        (1 << (bits-int(signed)))-1)
    elif kind in ("real", "real32"):
        value = number(value, "Real write value")
    else:
        value = plain_text(value, "String write value", 1024)
    return {**result, "address": address, "value": value, "type": kind}


def _parameter_options(options):
    result = {}
    for key in ("alias", "unit"):
        if options.get(key) not in ("", None):
            result[key] = plain_text(options[key], "Parameter "+key, 128)
    if options.get("precision") not in ("", None):
        result["precision"] = integer(options["precision"], "Parameter precision", 0, 12)
    for key in ("min", "max"):
        if options.get(key) not in ("", None):
            result[key] = number(options[key], "Parameter "+key)
    if "min" in result and "max" in result and result["min"] > result["max"]:
        raise ValueError("Parameter minimum exceeds maximum")
    return result


def _optional_dimension(value, field, minimum, maximum):
    if value is None or value == "":
        return None
    return integer(value, field, minimum, maximum)


def normalize_popups(rows):
    if not isinstance(rows, list) or len(rows) > 1000:
        raise ValueError("Invalid popup catalog size")
    output, ids, triggers = [], set(), set()
    for popup in rows:
        ident = integer(popup["id"], "Popup ID", 1, 65535)
        if ident in ids:
            raise ValueError(f"Duplicate Popup ID {ident}")
        ids.add(ident)
        trigger = popup.get("trigger")
        if trigger not in ("popup_id", "step"):
            raise ValueError(f"Popup {ident}: choose Popup ID or Step as trigger")
        value = integer(popup.get("value"), "Trigger value", int(trigger == "popup_id"), 65535)
        if (trigger, value) in triggers:
            raise ValueError(f"Duplicate popup trigger {trigger} {value}")
        triggers.add((trigger, value))
        title = plain_text(popup.get("title"), "Popup title", 256, required=True)
        message = plain_text(popup.get("message"), "Message")
        blink = flag(popup.get("blink"), "Blink")
        media = popup.get("media") or ""
        items = popup.get("content")
        if items is None:
            items = [{"type": "text", "text": message, "blink": blink}] if message else []
            if media:
                kind = "video" if Path(media).suffix.lower() in MEDIA_TYPES["video"] else "image"
                items.append({"type": kind, "path": media})
        buttons = [_button(b) for b in popup.get("buttons", [])]
        if len({b["label"].casefold() for b in buttons}) != len(buttons):
            raise ValueError(f"Popup {ident}: duplicate button name")
        tags = [plain_text(t, "Telegram tag", 128, True) for t in popup.get("parameters", [])]
        if len(set(tags)) != len(tags):
            raise ValueError(f"Popup {ident}: duplicate telegram tag")
        options = popup.get("parameter_options", {})
        if not isinstance(options, dict) or set(options) - set(tags):
            raise ValueError(f"Popup {ident}: invalid parameter options")
        content = [_content(item, ident, i) for i, item in enumerate(items)]
        kind = str(popup.get("popup_type") or ("inspection" if buttons else "information")).strip().lower()
        if kind not in POPUP_TYPES:
            raise ValueError(f"Popup {ident}: unknown popup type")
        first_text = next((i for i in content if i["type"] == "text"), {})
        first_media = next((i for i in content if i["type"] in MEDIA_TYPES), {})
        output.append({
            "id": ident, "trigger": trigger, "value": value, "title": title,
            "enabled": flag(popup.get("enabled"), "Enable", True), "popup_type": kind,
            "width_px": _optional_dimension(popup.get("width_px"), "Popup width (px)", 320, 3840),
            "height_px": _optional_dimension(popup.get("height_px"), "Popup height (px)", 300, 2160),
            "message": first_text.get("text", ""), "blink": first_text.get("blink", False),
            "media": first_media.get("url", ""), "content": content, "parameters": tags,
            "parameter_options": {t: _parameter_options(options.get(t, {})) for t in tags},
            "buttons": buttons,
        })
    return output


def operator_popup(popup):
    if popup is None:
        return None
    return {**popup, "content": [
        {**item, "filename": PureWindowsPath(item["path"]).name, "path": item["url"]} if item.get("url") else item
        for item in popup.get("content", [])
    ]}


def _write_destinations(tags, active_rows):
    destinations = {}
    for row in chain(tags, active_rows):
        if row["sheet"] != "PCWrite" or row["count"] != 1 and row["type"] != "string":
            continue
        source = row.get("source")
        if row["name"] in RESERVED_EVENTS or source and (not isinstance(source, str) or source in RESERVED_EVENTS):
            continue
        destinations.setdefault(("address", row["address"]), []).append(row)
        destinations.setdefault(("tag", row["name"]), []).append(row)
    return destinations


def _resolve_button(button, destinations):
    if not button.get("write_enabled", bool(button.get("address"))):
        return
    address = button["address"]
    tag = button.get("destination_tag")
    if not tag and address in ("SIM.OK", "SIM.REJECT"):
        if button.get("type") != "boolean" or type(button["value"]) is not bool:
            raise ValueError(f"{address} requires a Boolean write")
        return
    key = ("tag", tag) if tag else ("address", address)
    bindings = destinations.get(key, ())
    if len(bindings) != 1:
        raise ValueError(f"{key[1]} must identify a permitted PCWrite destination")
    row = bindings[0]
    if tag and len(destinations[("address", row["address"])]) != 1:
        raise ValueError(f"PCWrite destination tag {tag} has an ambiguous address")
    if tag and address and address != row["address"]:
        raise ValueError(f"PCWrite destination tag {tag} changed address. Reimport the popup master.")
    address = row["address"]
    kind = row["type"]
    actual = button["type"]
    if address in ("SIM.OK", "SIM.REJECT") and actual != "boolean":
        raise ValueError(f"{address} requires a Boolean write")
    if (actual != kind and not (actual == "integer" and kind.startswith(("int", "uint")))
            and not (actual == "real" and kind == "real32")):
        raise ValueError(f"{address}: write type does not match {kind}")
    if not address.startswith("SIM."):
        encode({**row, "byte_order": "low_first", "encoding": "ascii"}, button["value"])
    elif kind == "string" and len(button["value"]) > row["count"]:
        raise ValueError(f"{address}: value exceeds configured string length")
    return row


def validate_button_binding(button, tags, active_rows):
    """Recheck the currently active mapping immediately before an operator write."""
    return _resolve_button(button, _write_destinations(tags, active_rows))


def validate_popup_bindings(popups, tags, active_rows, telegram_keys=()):
    """Return the validated catalog with named PCWrite destinations pinned to their current address."""
    available = {row["name"] for row in active_rows if row["sheet"] == "Telegram" and row["count"] == 1}
    available.update(telegram_keys)
    destinations = _write_destinations(tags, active_rows)
    validated = []
    for popup in popups:
        for name in popup["parameters"]:
            if name not in available:
                raise ValueError(f"Popup {popup['id']}: unknown live telegram tag {name}")
        buttons = []
        for button in popup["buttons"]:
            binding = _resolve_button(button, destinations)
            buttons.append({**button, "address": binding["address"]} if binding else button)
        validated.append({**popup, "buttons": buttons})
    return validated
