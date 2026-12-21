import asyncio
from types import SimpleNamespace
from desktop.plc.configuration_readback import compare
from desktop.plc.plc_transactions import plan_writes

def fixture():
    fields=[
        dict(sheet="Calibration",name="B",source="polynomial_b",address="D100",type="real32",count=2),
        dict(sheet="Calibration",name="C",source="polynomial_c",address="D104",type="real32",count=2),
        dict(sheet="Calibration",name="ABS",source="absolute",address="M200",type="boolean",count=2),
        dict(sheet="SystemSetup",name="Mode",source="misc_int",address="D300",type="int16",count=1),
        dict(sheet="TripLimits",name="Max",source="fault_max",address="D400",type="real32",count=1)]
    recipe={"calibration":{"polynomial_b":[.003617,.003617],"polynomial_c":[0.,1.],"absolute":[True,False]},
            "setup":{"misc_int":-12},"trip_limits":{"fault_max":1000.}}
    sheets={"calibration":"Calibration","setup":"SystemSetup","trip_limits":"TripLimits"}
    def prepare(recipe,groups):
        return [(g,plan_writes([r for r in fields if r["sheet"]==sheets[g]],
                {r["name"]:recipe[g][r["source"]] for r in fields if r["sheet"]==sheets[g]})) for g in groups]
    plc=SimpleNamespace(mapping={"rows":fields},prepare=prepare)
    memory={(t.device,t.start+i):w for _,ts in prepare(recipe,list(recipe)) for t in ts for i,w in enumerate(t.payload)}
    return plc,recipe,memory

def test_read_only_configuration_comparison():
    plc,recipe,memory=fixture()
    requests=[]
    async def read(addr,count):
        requests.append((addr,count))
        return tuple(memory[addr[0],int(addr[1:])+i] for i in range(count))
    result=asyncio.run(compare(plc,recipe,list(recipe),read))
    assert result["total"]==result["matched"]==8
    assert not result["mismatched"]
    assert requests==[("D100",8),("M200",2),("D300",1),("D400",2)]
    assert result["rows"][0]["source_value"]=="0.003617"
    assert result["rows"][6]["actual"]=="-12"
    memory["D",106]=1
    memory["M",200]=False
    result=asyncio.run(compare(plc,recipe,list(recipe),read))
    assert result["mismatched"]==2
    assert {r["address"] for r in result["rows"] if not r["match"]}=={"D106","M200"}
    # No write method exists on the test adapter; only reads can occur.

def test_bad_readback_never_reports_pass():
    plc,recipe,memory=fixture()
    async def truncated(addr,count):return (0,)*(count-1)
    try:asyncio.run(compare(plc,recipe,["calibration"],truncated))
    except ValueError as exc:assert "length mismatch" in str(exc)
    else:raise AssertionError("Truncated PLC read was accepted")
    async def invalid_bits(addr,count):
        if addr.startswith("M"):return (1,0)
        return tuple(memory[addr[0],int(addr[1:])+i] for i in range(count))
    try:asyncio.run(compare(plc,recipe,["calibration"],invalid_bits))
    except ValueError as exc:assert "Invalid bit readback" in str(exc)
    else:raise AssertionError("Invalid bit read was accepted")

def test_missing_file_value_is_skipped_not_mismatched():
    from desktop.configuration.dtlg_setup import AvailableValues
    fields=[
        dict(sheet="SystemSetup",name="Known",source="known",address="D400",type="int16",count=1),
        dict(sheet="SystemSetup",name="Missing",source="missing",address="D401",type="int16",count=1)]
    values=AvailableValues()
    values["known"]=2
    values.skipped["missing"]="No matching value in DTLG file"
    plc=SimpleNamespace(mapping={"rows":fields},prepare=lambda recipe,groups:[
        ("setup",plan_writes(fields[:1],{"Known":2}))])
    requests=[]
    async def read(addr,count):
        requests.append((addr,count))
        return (2,)
    result=asyncio.run(compare(plc,{"setup":values},["setup"],read))
    assert requests==[("D400",1)]
    assert (result["matched"],result["mismatched"],result["checked"],result["skipped"],result["total"])==(1,0,1,1,2)
    skipped=result["rows"][-1]
    assert skipped["skipped"] and skipped["match"] is None and skipped["actual"]=="Not read"
