"""One project, one layout. Never silently migrate or mix existing data."""
from dataclasses import dataclass
from pathlib import Path
import os

FOLDERS={
    "settings":"configuration",
    "plc":"configuration/plc",
    "display":"configuration/display",
    "faults":"configuration/faults",
    "downloads":"configuration/downloads",
    "security":"security",
    "audit":"audit",
    "database":"database",
    "logs":"logs",
    "backups":"backups",
    "media":"media",
    "calibration":"inputs/calibration",
    "system_setup":"inputs/system_setup",
    "profiles":"inputs/profiles",
    "reports":"reports",
    "diagnostics":"diagnostics",
}
MARKER=".data-layout-v1"

@dataclass(frozen=True)
class DataLayout:
    root: Path
    organized: bool

    def folder(self,name):
        relative=FOLDERS[name]
        if self.organized:return self.root/relative
        return self.root/"backups" if name=="backups" else self.root

    @property
    def password_file(self):
        return self.folder("security")/"initial-admin-password.txt"

    @classmethod
    def open(cls,root,mode="auto"):
        # Caller holds the project lock. Existing installations keep their paths.
        root=Path(root)
        if mode not in ("auto","legacy","organized"):
            raise ValueError("DASHBOARD_DATA_LAYOUT must be auto, legacy or organized")
        marker=root/MARKER
        if marker.exists():
            if marker.read_text(encoding="utf8").strip()!="1":
                raise ValueError("Unknown project data layout version")
            if mode=="legacy":raise ValueError("Project uses organized layout; refusing legacy startup")
            # A structured root must not also contain legacy database/config files.
            if any(p.is_file() and (p.suffix in (".json",".sqlite",".csv",".jsonl") or p.name=="initial-admin-password.txt") for p in root.iterdir()):
                raise ValueError("Mixed legacy and organized project data; resolve before startup")
            organized=True
        else:
            existing=any(p.name!=".project.lock" for p in root.iterdir())
            if existing and mode=="organized":
                raise ValueError("Existing project data detected; use legacy mode or a separate new data root")
            organized=not existing and mode!="legacy"
            if organized:
                # Write marker before creating directories, so interrupted initialization
                # cannot accidentally be interpreted as a flat legacy project.
                with marker.open("x",encoding="utf8") as stream:
                    stream.write("1\n")
                    stream.flush()
                    os.fsync(stream.fileno())
        result=cls(root,organized)
        if organized:
            for name in FOLDERS:result.folder(name).mkdir(parents=True,exist_ok=True)
            for kind in ("regular","critical"): (result.folder("logs")/kind).mkdir(exist_ok=True)
        return result

def selected_layout_mode():
    # Explicit legacy data roots were already supported by source scripts and QA.
    # Their default is auto only when a marker exists; callers can opt into auto
    # or organized for a new root. A normal fresh development project is organized.
    return os.getenv("DASHBOARD_DATA_LAYOUT","auto" if "DASHBOARD_DATA" not in os.environ else "legacy")
