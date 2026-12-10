"""Guard against shipping the UI without its matching API routes."""
from pathlib import Path
from html.parser import HTMLParser
from desktop.app import app

ROOT=Path(__file__).resolve().parents[1]

class Elements(HTMLParser):
    def __init__(self):
        super().__init__();self.ids={}
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if "id" in attrs:
            assert attrs["id"] not in self.ids
            self.ids[attrs["id"]]=(tag,attrs)

def test_fault_workspace_contract():
    page=Elements()
    page.feed((ROOT/"frontend/tools/fault.html").read_text(encoding="utf8"))
    for name in ("fhHistory","fhAnalysis","fhFilters","fhRows","fhDetails","fhMetrics","fhEmpty","fhAnalysisEmpty","fhToday","fhWeek","fhAll"):
        assert name in page.ids
    assert page.ids["fhHistory"][1]["aria-selected"]=="true"
    assert "hidden" in page.ids["fhAnalysisPanel"][1]
    paths={r.path for r in app.routes if "GET" in getattr(r,"methods",set())}
    assert {"/api/fault-history","/api/fault-analysis"}<=paths
