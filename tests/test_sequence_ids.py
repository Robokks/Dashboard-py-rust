from io import BytesIO
from pathlib import Path
import pytest
from openpyxl import load_workbook
from desktop.configuration import sequence_ids as ids
from desktop.configuration.profile import load_profile

ROOT=Path(__file__).resolve().parents[1]

def test_excel_roundtrip_and_formula_text(tmp_path, monkeypatch):
    value={"steps":{"2":"Wait for part","12":"=literal text"},"interlocks":{"101":"Guard open"}}
    raw=ids.export_xlsx(value)
    assert ids.import_xlsx(raw)==value
    book=load_workbook(BytesIO(raw))
    assert book["Sequence"]["B3"].data_type=="s"
    book.close()
    monkeypatch.setenv("DASHBOARD_DATA",str(tmp_path))
    project=tmp_path/"seal-press-demo"
    project.mkdir()
    ids.save(project/"sequence-ids.json",value)
    p=load_profile(ROOT,"seal-press-demo")
    assert p["steps"]==value["steps"] and p["interlocks"]==value["interlocks"]

@pytest.mark.parametrize("row",[(2,"Duplicate"),(-1,"Negative"),(65536,"Too large"),(2.5,"Decimal"),(7,None),(7,"=1+1")])
def test_invalid_workbook_rejected(row):
    book=load_workbook(BytesIO(ids.export_xlsx({"steps":{"2":"Wait"},"interlocks":{}})))
    book["Sequence"].append(row)
    out=BytesIO()
    book.save(out);book.close()
    with pytest.raises(ValueError):ids.import_xlsx(out.getvalue())
