"""Profile-independent simulator workflow helpers. Physical outputs deliberately prohibited."""
from uuid import uuid4


def choose_recipe(settings,serial,part):
    b=settings["barcode"]
    if b["scan_order"]=="part_serial" and not part:raise ValueError("Part number required")
    key=part if b["scan_order"]=="part_serial" else serial
    if b["scan_order"]=="serial" and b.get("serial_length",0):
        start=b.get("serial_start",0);length=b["serial_length"]
        if len(serial)<start+length:raise ValueError("Serial too short for mapping")
        key=serial[start:start+length]
    mapping=b["mapping"]
    if (mapping or len(settings["recipes"])>1) and key not in mapping:
        raise ValueError("No matching recipe; configure barcode-to-profile mapping")
    return mapping.get(key,next(iter(settings["recipes"])))

def sequence_available(telegram):
    return (telegram.get("connected") and telegram.get("sequence_on")
            and telegram.get("bench_status") not in (2,3)
            and all(fault == -1 for fault in telegram.get("faults", ())))


def _trigger_matches(popup, telegram):
    return popup.get("enabled", True) and telegram.get(popup["trigger"]) == popup["value"]


def _priority(popup):
    interactive = popup.get("popup_type") in ("inspection", "confirmation") or bool(popup["buttons"])
    return (not interactive, popup["trigger"] != "popup_id")


def _choose_popup(settings, telegram):
    matches = (p for p in settings["popups"] if _trigger_matches(p, telegram))
    return min(matches, key=_priority, default=None)


def active_popup(settings, telegram):
    if sequence_available(telegram) and telegram.get("pc_command") != 1:
        return _choose_popup(settings, telegram)
    return None


def _button(popup, label):
    for button in popup["buttons"]:
        if button["label"] == label:
            return button
    raise ValueError("Unknown popup button")


def popup_write(settings, telegram, popup_id, button):
    popup = active_popup(settings, telegram)
    if not popup or popup["id"] != popup_id:
        raise ValueError("Popup no longer active")
    selected = _button(popup, button)
    return {"address": selected.get("address"), "value": selected.get("value"), "simulated": True}


class PopupManager:
    """Hold one instruction occurrence until its own trigger clears or the sequence cancels."""

    def __init__(self):
        self.instruction = None
        self.occurrence = None
        self.response = None
        self.barcode_active = False

    def observe(self, settings, telegram):
        available = sequence_available(telegram)
        self.barcode_active = bool(available and telegram.get("pc_command") == 1)
        if available and self.instruction and _trigger_matches(self.instruction, telegram):
            # A higher-priority barcode temporarily hides this same occurrence and its response.
            return
        instruction = _choose_popup(settings, telegram) if available and not self.barcode_active else None
        if instruction is not self.instruction:
            self.instruction = instruction
            self.occurrence = uuid4().hex if instruction else None
            self.response = None

    def state(self):
        if self.instruction and not self.barcode_active:
            return {**self.instruction, "occurrence": self.occurrence, "response": self.response}
        return None

    def button(self, popup_id, occurrence, label):
        if (not self.instruction or self.barcode_active or self.occurrence != occurrence
                or self.instruction["id"] != popup_id):
            raise ValueError("Popup occurrence changed or is unavailable")
        if self.response:
            if self.response["button"] == label:
                return None  # Idempotent replay after an HTTP failure or a second click.
            raise ValueError("Another response was already recorded for this popup")
        return _button(self.instruction, label)
