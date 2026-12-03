from io import BytesIO
from openpyxl import Workbook
import pytest
from desktop.fault_catalog import FaultCatalog,import_catalog

def test_csv_lookup_persistence(tmp_path):
    data=b"Fault ID,Fault Name,Cause,Remedy\n205,Drive fault,Overload,Inspect drive\n-2,Other,Test,Clear test\n"
    value=import_catalog(data,"csv")
    c=FaultCatalog(tmp_path,{})
    c.save(value)
    c=FaultCatalog(tmp_path,{})
    assert c.active([-1,205,205,9])==[
        {"id":9,"name":"Unknown fault","cause":"Not configured","remedy":"Not configured"},
        {"id":205,"name":"Drive fault","cause":"Overload","remedy":"Inspect drive"}]
    with pytest.raises(ValueError):import_catalog(data+b"205,Duplicate,Cause,Remedy\n","csv")
    with pytest.raises(ValueError):import_catalog(data+b"-1,Normal,Cause,Remedy\n","csv")

def test_xlsx_fault_list_and_formula():
    book=Workbook();ws=book.active;ws.title="Fault List"
    ws.append(["FAULT ID","FAULT NAME","CAUSE","REMEDIES"]);ws.append([205,"Fault","Cause","Remedy"])
    data=BytesIO();book.save(data)
    assert import_catalog(data.getvalue(),"xlsx")["205"]["remedy"]=="Remedy"
    ws["C2"]="=1+1";data=BytesIO();book.save(data)
    with pytest.raises(ValueError,match="Formula"):import_catalog(data.getvalue(),"xlsx")
