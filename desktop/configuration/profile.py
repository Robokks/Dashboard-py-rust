"""Versioned project profiles; no project-specific values in the UI code."""
import json
import os
import re
from pathlib import Path

def profile_source(root: Path, name: str) -> Path:
    directory = os.getenv("DASHBOARD_PROFILE_DIR")
    if directory:
        return Path(directory) / (name + ".json")
    project = Path(os.getenv("DASHBOARD_DATA", str(Path.home()/".dashboard-sim"))) / name
    config = project / "configuration" if (project / ".data-layout-v1").exists() else project
    restored = config / "profile-definition.json"
    return restored if restored.is_file() else root / "config" / "profiles" / (name + ".json")


def apply_seal_press_torque_overview(profile):
    """Preserve the SML PLC bindings while updating their operator display labels."""
    if profile.get("id")!="seal-press-demo":return
    replacements={
        "lh_servo_press_load":{"id":"T0_LH SERVO TORQUE","label":"LH Servo Load","unit":"N"},
        "rh_servo_press_load":{"id":"T0_RH SERVO TORQUE","label":"RH Servo Load","unit":"N"},
    }
    overview=profile.get("overview")
    if not isinstance(overview,list):return
    known={tag["id"] for tag in profile["tags"]}
    for old,tag in replacements.items():
        if old in overview:
            if tag["id"] not in known:
                profile["tags"].append(dict(tag))
                known.add(tag["id"])
            profile["overview"]=[tag["id"] if key==old else key for key in profile["overview"]]
        # Already-migrated/restored definitions may still carry the old Torque label.
        if tag["id"] in profile["overview"]:
            for existing in profile["tags"]:
                if existing["id"]==tag["id"]:
                    existing.update(label=tag["label"],unit=tag["unit"])


def load_profile(root: Path, name: str | None = None) -> dict:
    """Validate the profile before any engine or data store starts."""
    name = name or os.getenv("DASHBOARD_PROFILE", "seal-press-demo")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", name):
        raise ValueError("Invalid project profile name")
    profile = json.loads(profile_source(root, name).read_text(encoding="utf-8"))
    if profile.get("schema_version") != 1 or profile.get("id") != name:
        raise ValueError("Unsupported profile identity/version")
    for field in ("title", "client", "company"):
        if not isinstance(profile.get(field), str) or not profile[field].strip():
            raise ValueError("Missing profile " + field)
    if "client_logo" in profile:
        logo = profile["client_logo"]
        if (not isinstance(logo, dict) or set(logo) != {"asset", "alt"}
                or not isinstance(logo["asset"], str)
                or not re.fullmatch(r"[a-z0-9][a-z0-9-]*\.png", logo["asset"])
                or not isinstance(logo["alt"], str) or not logo["alt"].strip()):
            raise ValueError("Invalid client logo")
    tags = profile["tags"]
    apply_seal_press_torque_overview(profile)
    ids = {t["id"] for t in tags}
    if len(ids) != len(tags) or not all(isinstance(t["id"],str) and isinstance(t["label"],str) and isinstance(t["unit"],str) for t in tags):
        raise ValueError("Invalid or duplicate tag")
    for field in ("overview","digital","results"):
        if not isinstance(profile[field], list) or any(x not in ids for x in profile[field]):
            raise ValueError("Unknown tag in " + field)
    if len(profile["digital"]) > 25 or len(profile["overview"]) > 12:
        raise ValueError("Too many display slots")
    if "overview_io" in profile:
        overview_io = profile["overview_io"]
        if not isinstance(overview_io, dict) or set(overview_io) != {"DO", "DI"}:
            raise ValueError("Overview I/O requires DO and DI channel lists")
        for names in overview_io.values():
            if not isinstance(names, list) or len(names) > 64 or any(
                not isinstance(name, str) or not name.strip() or len(name) > 128 for name in names
            ):
                raise ValueError("Invalid overview I/O channel list")
            if len({" ".join(name.lower().split()) for name in names}) != len(names):
                raise ValueError("Duplicate overview I/O channel")
    for plot in profile["trend"]:
        if plot["tag"] not in ids or not isinstance(plot["max"],(int,float)) or not 0 < plot["max"] < float("inf") or not re.fullmatch(r"#[0-9a-fA-F]{6}",plot["color"]):
            raise ValueError("Invalid trend configuration")
    if len(profile["mimic"]) != 3 or not all(isinstance(x,str) for x in profile["mimic"]):
        raise ValueError("Expected three mimic labels")
    if profile.get("mimic_type", "generic") not in ("generic", "seal_press", "transmission", "hydraulic"):
        raise ValueError("Unsupported mimic type")
    # The actual stroke endpoints may be reversed; reject undefined/invalid scaling.
    if profile.get("mimic_type") == "seal_press":
        motion=profile.get("press_motion",{})
        for side in ("lh","rh"):
            axis=motion.get(side,{})
            if axis.get("tag") not in ids or not isinstance(axis.get("unit"),str):
                raise ValueError("Invalid press feedback tag")
            values=[axis.get(k) for k in ("retracted","extended")]
            if any(type(v) not in (float,int) or not -float("inf") < v < float("inf") for v in values) or values[0]==values[1]:
                raise ValueError("Invalid press stroke calibration")
    for key in ("poll_ms","screen_ms"):
        if type(profile[key]) is not int or not 20 <= profile[key] <= 10000:
            raise ValueError("Invalid engine period")
    from .sequence_ids import read
    project = Path(os.getenv("DASHBOARD_DATA", str(Path.home()/".dashboard-sim"))) / name
    config = project / "configuration" if (project / ".data-layout-v1").exists() else project
    profile.update(read(config / "sequence-ids.json", {
        "steps": profile.get("steps", {}), "interlocks": profile.get("interlocks", {})}))
    return profile
