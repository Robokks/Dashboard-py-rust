import pytest
from desktop.configuration.legacy_calibration import HEADER,parse,mapped_values
from desktop.configuration.download_sources import retrieve,validate_sources
from desktop.plc.plc_transactions import plan_writes

def fixture():
    lines=["\t".join(HEADER)]
    for i in range(10):
        lines.append("\t".join([f"A{i}",f"Sensor {i}","NA","0.000000","1.000000","0.000000",f"Sensor {i}","COUNTS",
                      "27648.000000","NA","100.000000","0.003617","1.000000" if i==9 else "0.000000",
                      "0.000000","1" if i in (0,9) else "0","1" if i in (0,9) else "0","3 Months",
                      "05:30:00 & 01-01-1904","05:30:00 & 31-03-1904"]))
    return ("\r\n".join(lines)+"\r\n").encode()

def test_exact_layout_and_explicit_mapping(tmp_path):
    file=tmp_path/"T01.xls";file.write_bytes(fixture())
    rows=parse(fixture())
    assert len(rows)==10
    assert [r["index"] for r in rows]==["A"+str(i) for i in range(10)]
    assert rows[0]["linear_m"]==0.003617 and rows[0]["polynomial_b"]==1
    assert rows[9]["linear_offset"]==1 and rows[0]["samples"]=="0.000000"
    assert rows[0]["invert"]==rows[0]["absolute"]==1
    fields=[
        {"sheet":"Calibration","name":"Gain","source":"linear_m","address":"D2200","type":"real32","count":10},
        {"sheet":"Calibration","name":"Offset","source":"linear_offset","address":"D2220","type":"real32","count":10},
        {"sheet":"Calibration","name":"Invert","source":"invert","address":"M100","type":"boolean","count":10},
        {"sheet":"Calibration","name":"Absolute","source":"absolute","address":"D2240","type":"uint16","count":10},
        *[{"sheet":"Calibration","name":key,"source":key,"address":f"D{2260+20*i}","type":"real32","count":10}
          for i,key in enumerate(("polynomial_a","polynomial_b","polynomial_c"))]]
    mapping={"rows":fields}
    values,bindings=mapped_values(rows,mapping)
    assert values["linear_m"]==[.003617]*10
    assert values["linear_offset"]==[0.]*9+[1.]
    assert values["invert"]==[True]+[False]*8+[True]
    assert values["absolute"]==[1]+[0]*8+[1]
    assert values["polynomial_a"]==[0.]*10
    assert values["polynomial_b"]==[1.]*10
    assert values["polynomial_c"]==[0.]*10
    assert set(values)=={"polynomial_a","polynomial_b","polynomial_c","linear_m","linear_offset","invert","absolute"}
    transfers=plan_writes(fields,{r["name"]:values[r["source"]] for r in fields})
    assert transfers and len(bindings)==7
    paths={"DEMO":{"calibration":str(file)}}
    assert validate_sources(paths,{"DEMO":{}})==paths
    assert retrieve({},paths["DEMO"],["calibration"],mapping)["calibration"]==values
    with pytest.raises(ValueError,match="count"):mapped_values(rows,{"rows":[{**fields[0],"count":9}]})
    with pytest.raises(ValueError,match="Unmapped"):mapped_values(rows,{"rows":[{**fields[0],"source":"calibration"}]})
    with pytest.raises(ValueError,match="MISC"):retrieve({},{"setup":str(file)},["setup"],mapping)
    with pytest.raises(ValueError,match="Missing calibration bindings"):mapped_values(rows,{"rows":fields[:-1]})
    with pytest.raises(ValueError,match="Duplicate write binding"):mapped_values(rows,{"rows":fields+[{"sheet":"Calibration","name":"A9 offset","source":"A9.linear_offset","address":"D2400","type":"real32","count":1}]})
    for key in ("samples","rated_output","full_scale"):
        with pytest.raises(ValueError,match="Unmapped"):mapped_values(rows,{"rows":fields+[{"sheet":"Calibration","name":key,"source":key,"address":"D2400","type":"real32","count":10}]})
    # Metadata must not affect write values, even when absent or nonnumeric.
    meta=fixture().replace(b"27648.000000",b"NA").replace(b"100.000000",b"").replace(b"\t0.000000\t1\t1\t3 Months",b"\tNA\t1\t1\t3 Months")
    assert mapped_values(parse(meta),mapping)[0]==values

def test_reject_bad_legacy_data():
    data=fixture()
    with pytest.raises(ValueError,match="Duplicate"):parse(data.replace(b"A9\t",b"A8\t"))
    with pytest.raises(ValueError,match="contiguous"):parse(data.replace(b"A9\t",b"A11\t"))
    with pytest.raises(ValueError,match="non-finite"):parse(data.replace(b"0.003617",b"NaN"))
    with pytest.raises(ValueError,match="header"):parse(b"unrelated\ttext\n")
