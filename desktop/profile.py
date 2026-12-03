"""Versioned project profiles; no project-specific values in the UI code."""
import json
import os
import re
from pathlib import Path

def load_profile(root: Path, name: str | None = None) -> dict:
    """Validate the profile before any engine or data store starts."""
    name = name or os.getenv("DASHBOARD_PROFILE", "seal-press-demo")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", name):
        raise ValueError("Invalid project profile name")
    directory = Path(os.getenv("DASHBOARD_PROFILE_DIR", str(root / "config" / "profiles")))
    profile = json.loads((directory / (name + ".json")).read_text(encoding="utf-8"))
    if profile.get("schema_version") != 1 or profile.get("id") != name:
        raise ValueError("Unsupported profile identity/version")
    for field in ("title", "client", "company"):
        if not isinstance(profile.get(field), str) or not profile[field].strip():
            raise ValueError("Missing profile " + field)
    tags = profile["tags"]
    ids = {t["id"] for t in tags}
    if len(ids) != len(tags) or not all(isinstance(t["id"],str) and isinstance(t["label"],str) and isinstance(t["unit"],str) for t in tags):
        raise ValueError("Invalid or duplicate tag")
    for field in ("overview","digital","results"):
        if not isinstance(profile[field], list) or any(x not in ids for x in profile[field]):
            raise ValueError("Unknown tag in " + field)
    if len(profile["digital"]) > 25 or len(profile["overview"]) > 12:
        raise ValueError("Too many display slots")
    for plot in profile["trend"]:
        if plot["tag"] not in ids or not isinstance(plot["max"],(int,float)) or not 0 < plot["max"] < float("inf") or not re.fullmatch(r"#[0-9a-fA-F]{6}",plot["color"]):
            raise ValueError("Invalid trend configuration")
    if len(profile["mimic"]) != 3 or not all(isinstance(x,str) for x in profile["mimic"]):
        raise ValueError("Expected three mimic labels")
    if profile.get("mimic_type", "generic") not in ("generic", "seal_press", "transmission", "hydraulic"):
        raise ValueError("Unsupported mimic type")
    for key in ("poll_ms","screen_ms"):
        if type(profile[key]) is not int or not 20 <= profile[key] <= 10000:
            raise ValueError("Invalid engine period")
    return profile
