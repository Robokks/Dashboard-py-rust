import pytest
from desktop.configuration.legacy_setup import HEADER,parse,mapped_values
from desktop.configuration.download_sources import retrieve,validate_sources
from desktop.plc.plc_transactions import plan_writes

def fixture():
    lines=["\t".join(HEADER)]
    for i in range(50):
        lines.append("\t".join([
            "PLC PC Communication Bypass" if i==0 else f"Spare_B {i}", "1" if i in (48,49) else "0",
            "Machine_Mode Selection" if i==0 else f"SPARE_I{i+1}" if i<49 else "", "10" if i==0 else "0" if i<49 else "",
            "PC PLC Communication Flt Dly Sec" if i==0 else f"Spare_R_{i}", "12" if i==0 else "0",
            f"Dint-{i+1}" if i<20 else "", "0" if i<20 else ""]))
    return ("\r\n".join(lines)+"\r\n").encode()

def test_legacy_setup_counts_and_plan(tmp_path):
    data=parse(fixture())
    assert {k:len(v) for k,v in data.items()}=={"misc_bool":50,"misc_int":49,"misc_real":50,"misc_dint":20}
    fields=[{"sheet":"SystemSetup","name":key,"source":key,"address":address,"type":kind,"count":count}
        for key,address,kind,count in [("misc_bool","M100","boolean",50),("misc_int","D1000","int16",49),
         ("misc_real","D1100","real32",50),("misc_dint","D1200","int32",20)]]
    mapping={"rows":fields}
    values,bindings=mapped_values(data,mapping)
    assert values["misc_bool"][-2:]==[True,True]
    assert values["misc_int"][0]==10 and values["misc_real"][0]==12.
    assert len(bindings)==4 and plan_writes(fields,values)
    file=tmp_path/"MISC PARS.xls";file.write_bytes(fixture())
    paths={"setup":str(file)}
    assert validate_sources({"DEMO":paths},{"DEMO":{}})
    assert retrieve({},paths,["setup"],mapping)["setup"]==values
    with pytest.raises(ValueError,match="explicit fault limits"):retrieve({},paths,["setup","trip_limits"],mapping)
    padded,_=mapped_values(data,{"rows":[{**fields[0],"count":51},*fields[1:]]})
    assert padded["misc_bool"][-1] is False and padded.padded["misc_bool"]==50
    with pytest.raises(ValueError,match="configured count"):mapped_values(data,{"rows":[{**fields[0],"count":49},*fields[1:]]})
    with pytest.raises(ValueError,match="Missing SystemSetup"):mapped_values(data,{"rows":fields[1:]})
    assert "misc_dint" not in mapped_values(data,{"rows":fields[:3]})[0]
    trip=tmp_path/"faults.json";trip.write_text('{"fault_delay":[2,3]}')
    mapping["rows"].append({"sheet":"TripLimits","name":"Delay","source":"fault_delay","address":"D1400","type":"real32","count":2})
    paths["trip_limits"]=str(trip)
    assert retrieve({},paths,["setup","trip_limits"],mapping)["trip_limits"]=={"fault_delay":[2,3]}
    trip.write_text('{"wrong":[2,3]}')
    with pytest.raises(ValueError,match="exactly match"):retrieve({},paths,["setup","trip_limits"],mapping)

def test_invalid_or_binary():
    with pytest.raises(ValueError,match="binary datalog"):parse(b"DTLG"+b"\0"*20)
    with pytest.raises(ValueError,match="bypass"):parse(fixture().replace(b"Bypass\t0",b"Bypass\t1"))
    with pytest.raises(ValueError,match="non-finite"):parse(fixture().replace(b"\t12\t",b"\tNaN\t"))
    with pytest.raises(ValueError,match="integer"):parse(fixture().replace(b"Selection\t10",b"Selection\t10.5"))
