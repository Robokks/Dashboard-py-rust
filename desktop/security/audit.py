"""Bounded local JSON-lines audit, separate from the database and probe metrics."""
import json
from datetime import datetime,timezone
from pathlib import Path
class Audit:
    def __init__(self,root):self.path=Path(root)/"audit.jsonl"
    def add(self,actor,action,detail=""):
        if self.path.exists() and self.path.stat().st_size>5*1024*1024:
            self.path.replace(self.path.with_suffix(".previous"))
        with self.path.open("a",encoding="utf8") as f:
            f.write(json.dumps({"time":datetime.now(timezone.utc).isoformat(),"actor":actor,"action":action,"detail":detail},default=str)+"\n")
    def tail(self):
        if not self.path.exists():return []
        return [json.loads(x) for x in self.path.read_text(encoding="utf8").splitlines()[-200:]]
