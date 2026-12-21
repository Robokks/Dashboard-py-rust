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


def test_shared_polynomial_registers_use_linear_xls_coefficients(tmp_path):
    import struct
    rows=parse(fixture().replace(b"0.000000\t1.000000\t0.000000",b"0.125000\t8.000000\t9.000000"))
    fields=[
        *[{"sheet":"Calibration","name":key,"source":key,"address":f"D{2260+20*i}","type":"real32","count":10}
          for i,key in enumerate(("polynomial_a","polynomial_b","polynomial_c"))],
        {"sheet":"Calibration","name":"Invert","source":"invert","address":"M100","type":"boolean","count":10},
        {"sheet":"Calibration","name":"Absolute","source":"absolute","address":"D2400","type":"uint16","count":10}]
    mapping={"rows":fields}
    values,bindings=mapped_values(rows,mapping)
    assert set(values)=={"polynomial_a","polynomial_b","polynomial_c","invert","absolute"}
    assert values["polynomial_a"]==[.125]*10
    assert values["polynomial_b"]==[.003617]*10
    assert values["polynomial_c"]==[0.]*9+[1.]
    assert values["invert"]==[True]+[False]*8+[True]
    assert values["absolute"]==[1]+[0]*8+[1]
    assert [b["xls_source"] for b in bindings[:3]]==["polynomial_a","linear_m","linear_offset"]
    assert bindings[1]["values"]==values["polynomial_b"]
    # Check wire encoding at the configured PLC addresses, not hypothetical M/C registers.
    transfers=plan_writes(fields,{r["name"]:values[r["source"]] for r in fields})
    memory={t.device+str(t.start+i):word for t in transfers for i,word in enumerate(t.payload)}
    def real_at(addr):
        return struct.unpack("<f",struct.pack("<HH",memory[f"D{addr}"],memory[f"D{addr+1}"]))[0]
    assert real_at(2260)==.125
    assert real_at(2280)==pytest.approx(.003617)
    assert real_at(2318)==1.
    file=tmp_path/"T01.xls";file.write_bytes(fixture().replace(b"0.000000\t1.000000\t0.000000",b"0.125000\t8.000000\t9.000000"))
    assert retrieve({},{"calibration":str(file)},["calibration"],mapping)["calibration"]==values
    # An incomplete dedicated linear map must not silently switch mode.
    partial=fields+[{"sheet":"Calibration","name":"Gain","source":"linear_m","address":"D2200","type":"real32","count":10}]
    with pytest.raises(ValueError,match="linear_offset"):mapped_values(rows,{"rows":partial})
    with pytest.raises(ValueError,match="polynomial_c"):mapped_values(rows,{"rows":[f for f in fields if f["source"]!="polynomial_c"]})
    with pytest.raises(ValueError,match="count"):mapped_values(rows,{"rows":[{**fields[0],"count":9},*fields[1:]]})
    # Equivalent scalar bindings retain channel order and distinct offsets.
    scalar_fields=[{**f,"name":f"A{i}.{f['source']}","source":f"A{i}.{f['source']}","count":1} for f in fields for i in range(10)]
    scalar,trace=mapped_values(rows,{"rows":scalar_fields})
    assert scalar["A9.polynomial_c"]==1.
    assert scalar["A0.polynomial_c"]==0.
    assert scalar["A9.polynomial_b"]==.003617
    assert scalar["A0.polynomial_a"]==.125
    assert next(b for b in trace if b["source"]=="A9.polynomial_c")["xls_source"]=="A9.linear_offset"


def test_named_sml_calibration_with_separate_offset(tmp_path):
    import struct
    # Deliberately distinct values prevent writing offset to both C and Offset.
    rows=parse(fixture().replace(b"0.000000\t1.000000\t0.000000",b"0.125000\t8.000000\t9.000000"))
    names=["LH SERVO PRESS LOAD","RH SERVO PRESS LOAD",*[f"AI_SPARE {i}" for i in range(1,9)]]
    for row,name in zip(rows,names):row["parameter"]=name
    fields=[]
    for i,name in enumerate(names):
        for suffix,addr,kind in (
            ("A",f"D{200+2*i}","real32"),
            ("B",f"D{220+2*i}","real32"),
            ("C",f"D{240+2*i}","real32"),
            ("Offset",f"D{260+2*i}","real32"),
            ("Signed bit",f"M{900+i}","boolean"),
            ("ABS bit",f"M{910+i}","boolean")):
            source=f"{name} - {suffix}"
            fields.append(dict(sheet="Calibration",name=source,source=source,address=addr,type=kind,count=1))
    mapping={"rows":fields}
    values,bindings=mapped_values(rows,mapping)
    assert len(values)==len(bindings)==60
    assert values["LH SERVO PRESS LOAD - A"]==.125
    assert values["LH SERVO PRESS LOAD - B"]==.003617
    assert values["LH SERVO PRESS LOAD - C"]==9.
    assert values["AI_SPARE 8 - Offset"]==1.
    assert values["AI_SPARE 8 - C"]==9.
    assert values["LH SERVO PRESS LOAD - Signed bit"] is True
    assert values["RH SERVO PRESS LOAD - ABS bit"] is False
    assert [b["xls_source"] for b in bindings[:6]]==[
        "A0.polynomial_a","A0.linear_m","A0.polynomial_c","A0.linear_offset","A0.invert","A0.absolute"]
    transfers=plan_writes(fields,{r["name"]:values[r["source"]] for r in fields})
    memory={t.device+str(t.start+i):word for t in transfers for i,word in enumerate(t.payload)}
    def real_at(addr):
        return struct.unpack("<f",struct.pack("<HH",memory[f"D{addr}"],memory[f"D{addr+1}"]))[0]
    assert real_at(200)==.125
    assert real_at(220)==pytest.approx(.003617)
    assert real_at(258)==9.
    assert real_at(278)==1.
    assert memory["M900"] is True and memory["M911"] is False
    with pytest.raises(ValueError,match="Missing calibration bindings"):
        mapped_values(rows,{"rows":fields[:-1]})
    with pytest.raises(ValueError,match="Duplicate write binding"):
        mapped_values(rows,{"rows":fields+[{**fields[0],"source":"A0.polynomial_a","address":"D500"}]})
    with pytest.raises(ValueError,match="exactly one XLS row"):
        mapped_values(rows,{"rows":[{**fields[0],"source":"Unknown - A"},*fields[1:]]})
    with pytest.raises(ValueError,match="exactly one XLS row"):
        mapped_values([{**rows[0]}, {**rows[1],"parameter":names[0]},*rows[2:]],mapping)
    with pytest.raises(ValueError,match="count"):
        mapped_values(rows,{"rows":[{**fields[0],"count":2},*fields[1:]]})


def test_array_sml_calibration_with_separate_offset():
    rows=parse(fixture().replace(b"0.000000\t1.000000\t0.000000",b"0.125000\t8.000000\t9.000000"))
    fields=[{"sheet":"Calibration","name":key,"source":key,"address":f"D{200+20*i}",
             "type":"real32","count":10}
            for i,key in enumerate(("polynomial_a","polynomial_b","polynomial_c","linear_offset"))]
    fields += [
        {"sheet":"Calibration","name":key,"source":key,"address":f"M{900+10*i}",
         "type":"boolean","count":10} for i,key in enumerate(("invert","absolute"))]
    values,bindings=mapped_values(rows,{"rows":fields})
    assert values["polynomial_a"]==[.125]*10
    assert values["polynomial_b"]==[.003617]*10
    assert values["polynomial_c"]==[9.]*10
    assert values["linear_offset"]==[0.]*9+[1.]
    assert [b["xls_source"] for b in bindings[:4]]==["polynomial_a","linear_m","polynomial_c","linear_offset"]


def test_named_calibration_only_mapped_lh_rh_channels():
    rows=parse(fixture().replace(b"0.000000\t1.000000\t0.000000",b"0.125000\t8.000000\t9.000000"))
    rows[0]["parameter"]="LH SERVO PRESS LOAD"
    rows[1]["parameter"]="RH SERVO PRESS LOAD"
    for i in range(2,len(rows)):rows[i]["parameter"]=f"AI_SPARE {i-1}"
    fields=[]
    for i in range(2):
        for suffix,addr,kind in (
            ("A",f"D{200+2*i}","real32"),
            ("B",f"D{220+2*i}","real32"),
            ("C",f"D{240+2*i}","real32"),
            ("Offset",f"D{260+2*i}","real32"),
            ("Signed bit",f"M{900+i}","boolean"),
            ("ABS bit",f"M{910+i}","boolean")):
            name=f"{rows[i]['parameter']} - {suffix}"
            fields.append(dict(sheet="Calibration",name=name,source=name,address=addr,type=kind,count=1))
    values,trace=mapped_values(rows,{"rows":fields})
    assert len(values)==len(trace)==12
    assert {b["xls_source"].split(".")[0] for b in trace}=={"A0","A1"}
    assert values["LH SERVO PRESS LOAD - B"]==.003617
    assert values["RH SERVO PRESS LOAD - C"]==9.
    transfers=plan_writes(fields,{r["name"]:values[r["source"]] for r in fields})
    touched={t.device+str(t.start+i) for t in transfers for i in range(len(t.payload))}
    expected={f"D{a+i}" for a in (200,220,240,260) for i in range(4)}
    expected|={"M900","M901","M910","M911"}
    assert touched==expected
    # A mapped RH channel with a missing coefficient is still rejected.
    with pytest.raises(ValueError,match="A1.absolute"):
        mapped_values(rows,{"rows":fields[:-1]})
    # Adding part of a spare mapping likewise requires the rest of its fields.
    spare={"sheet":"Calibration","name":"AI_SPARE 1 - A","source":"AI_SPARE 1 - A",
           "address":"D204","type":"real32","count":1}
    with pytest.raises(ValueError,match="A2"):
        mapped_values(rows,{"rows":fields+[spare]})
    # Explicit scalar bindings can select a subset too.
    explicit=[{**field,"source":b["xls_source"].replace(".linear_m",".polynomial_b")
              if field["name"].endswith(" - B") else b["xls_source"]}
              for field,b in zip(fields,trace)]
    explicit_values,explicit_trace=mapped_values(rows,{"rows":explicit})
    assert len(explicit_values)==len(explicit_trace)==12

def test_short_calibration_array_zero_fill():
    rows=parse(fixture())[:2]
    fields=[dict(sheet="Calibration",name=k,source=k,address=a,type=t,count=10)
            for k,a,t in [("polynomial_a","D200","real32"),("polynomial_b","D220","real32"),
            ("polynomial_c","D240","real32"),("linear_offset","D260","real32"),
            ("invert","M900","boolean"),("absolute","M910","boolean")]]
    values,bindings=mapped_values(rows,{"rows":fields})
    assert values["polynomial_b"]==[.003617]*2+[0]*8
    assert values["invert"]==[True,False]+[False]*8
    assert all(b["initialized_count"]==8 for b in bindings)
    assert [(t.address,len(t.payload)) for t in plan_writes(fields,values)]==[("D200",80),("M900",20)]
