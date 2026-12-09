from pathlib import Path
from desktop.recording.report_paths import export_filename, suggested_destination

ROWS=[{"serial":"SN/001","repeat_no":2,"started":"2026-12-09T10:00:00+05:30"}]

def test_individual_serial_repeat_and_date():
    assert export_filename(ROWS,"reports",{},"xlsx")=="Individual_Report_SN_001_09-12-2026_Repeat_2.xlsx"

def test_summary_period_names():
    assert export_filename(ROWS,"summary",{"from_date":"2026-12-05","to_date":"2026-12-09"},"pdf")=="Summary_Report_05-12-2026_to_09-12-2026.pdf"
    assert export_filename(ROWS,"summary",{"from_date":"2026-12-09","to_date":"2026-12-09"},"xlsx")=="Summary_Report_09-12-2026.xlsx"
    assert export_filename(ROWS,"summary",{"from_date":"2026-12-09"},"pdf")=="Summary_Report_From_09-12-2026.pdf"
    assert export_filename(ROWS,"summary",{"to_date":"2026-12-09"},"pdf")=="Summary_Report_To_09-12-2026.pdf"
    assert export_filename(ROWS,"summary",{},"pdf")=="Summary_Report_09-12-2026.pdf"

def test_separate_export_folders(tmp_path,monkeypatch):
    monkeypatch.setenv("DASHBOARD_DATA",str(tmp_path))
    for fmt,folder in (("xlsx","Excel"),("pdf","PDF")):
        for mode,kind in (("reports","Individual"),("summary","Summary")):
            for demo in (False,True):
                name=export_filename(ROWS,mode,{},fmt,demo)
                root=tmp_path/"rig"/"reports"
                if demo:root=root/"Demo"
                path=suggested_destination("rig",name)
                assert path==root/folder/kind/name
                assert path.parent.is_dir()
    assert suggested_destination("rig","../unsafe.pdf") is None
    assert suggested_destination("rig","data.xlsx") is None
