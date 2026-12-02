"""Profile-independent simulator workflow helpers. Physical outputs deliberately prohibited."""
def choose_recipe(settings,serial,part):
    b=settings["barcode"]
    if b["scan_order"]=="part_serial" and not part:raise ValueError("Part number required")
    key=part if b["scan_order"]=="part_serial" else serial
    if b["scan_order"]=="serial" and b.get("serial_length",0):
        start=b.get("serial_start",0);length=b["serial_length"]
        if len(serial)<start+length:raise ValueError("Serial too short for mapping")
        key=serial[start:start+length]
    mapping=b["mapping"]
    if mapping and key not in mapping:raise ValueError("No matching recipe")
    return mapping.get(key,next(iter(settings["recipes"])))

def active_popup(settings,telegram):
    if not telegram.get("connected") or not telegram.get("sequence_on") or telegram.get("bench_status")==2:
        return None
    # ID takes precedence over step; duplicate trigger keys are rejected at configuration time.
    for trigger in ("popup_id","step"):
        for p in settings["popups"]:
            if p["trigger"]==trigger and telegram.get(trigger)==p["value"]:return p
    return None

def popup_write(settings,telegram,popup_id,button):
    p=active_popup(settings,telegram)
    if not p or p["id"]!=popup_id:raise ValueError("Popup no longer active")
    for b in p["buttons"]:
        if b["label"]==button:
            return {"address":b["address"],"value":b["value"],"simulated":True}
    raise ValueError("Unknown popup button")
