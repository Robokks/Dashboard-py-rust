"""Bounded local JSON-lines audit, safe for cooperating application processes."""
import json
from datetime import datetime,timezone
from pathlib import Path
from .file_mutex import file_mutex
class Audit:
    def __init__(self,root):self.path=Path(root)/"audit.jsonl"
    def add(self,actor,action,detail=""):
        with file_mutex(self.path.with_suffix(".lock")):
            if self.path.exists() and self.path.stat().st_size>5*1024*1024:
                self.path.replace(self.path.with_suffix(".previous"))
            with self.path.open("a",encoding="utf8") as f:
                f.write(json.dumps({"time":datetime.now(timezone.utc).isoformat(),"actor":actor,"action":action,"detail":detail},default=str)+"\n")
    def tail(self):
        with file_mutex(self.path.with_suffix(".lock")):
            if not self.path.exists():return []
            return [json.loads(x) for x in self.path.read_text(encoding="utf8").splitlines()[-200:]]
