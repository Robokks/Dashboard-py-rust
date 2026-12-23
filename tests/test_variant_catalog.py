import json
import tempfile
import unittest
from pathlib import Path
from desktop.configuration.model_catalog import ModelCatalog, revision, selection, match_serial, plc_values, BarcodeRejected
from desktop.storage.store import Store
from desktop.recording import press_reports

class ModelVariantTests(unittest.TestCase):
    def test_migrate_master_and_auto_match_variant(self):
        with tempfile.TemporaryDirectory() as tmp:
            c=ModelCatalog(tmp)
            def model(name,no,key,programs,preferred,bits):
                return dict(name=name,model_no=no,pattern=key,match_mode="master",programs=programs,preferred=preferred,adapter_selection=bits)
            a=model("Standard",1,"AB",[dict(label="First",value=1),dict(label="Second",value=2)],"Second",[True,False])
            b=model("SLD",2,"CD",[dict(label="First",value=3)],"First",[False,True])
            c.path.write_text(json.dumps(dict(models=[a,b],write_to_plc=True,selected=selection([a],"Standard","Second"),adapter_names=["A","B"])))
            old=c.path.read_bytes()
            v=c.read()
            self.assertEqual([p["value"] for p in v["program_master"]],[1,2,3])
            self.assertEqual(v["selected"]["program_value"],2)
            self.assertEqual(v["models"][1]["preferred"],"Test 3")
            self.assertEqual(v["models"][0]["variant"],"Standard")
            cfg=dict(serial_start=0,serial_length=2)
            self.assertEqual(match_serial(v,"ABxyz",cfg)["family"],"Standard")
            auto=match_serial(v,"CDxyz",cfg)
            self.assertEqual(auto["model_no"],2)
            self.assertEqual(auto["program_value"],3)
            self.assertEqual(auto["adapter_selection"],[False,True])
            self.assertEqual(v["selected"]["model"],"Standard")
            self.assertEqual(match_serial({**v,"selected":None},"CDxyz",cfg),auto)
            with self.assertRaises(BarcodeRejected):match_serial(v,"ZZxyz",cfg)
            v=c.select(v,selection(v["models"],"SLD","Test 3"))
            self.assertEqual(v["selected"]["adapter_selection"],[False,True])
            self.assertEqual(match_serial(v,"CDxyz",cfg)["model_no"],2)
            self.assertEqual(c.read(),v)
            self.assertEqual(c.path.with_name("model-catalog.legacy.json").read_bytes(),old)
            self.assertNotIn("programs",json.loads(c.path.read_text())["models"][0])
            self.assertEqual(plc_values(v["selected"],{"rows":[dict(sheet="PCWrite",name="Model",source="model_no",address="D4000",type="real32",count=1),dict(sheet="PCWrite",name="Program",source="drive_program_no",address="D4002",type="real32",count=1),dict(sheet="PCWrite",name="Adapters",source="adapter_selection",address="M750",type="boolean",count=2)]}),dict(model_no=2,drive_program_no=3,adapter_selection=[False,True]))
            with self.assertRaises(ValueError):c.edit(revision(v),v["models"],True,[dict(label="A",value=1),dict(label="B",value=1)])
            with self.assertRaises(ValueError):c.edit(revision(v),v["models"]+[dict(v["models"][0],name="dup",pattern="ZZ")],True,v["program_master"])

    def test_master_variant_snapshot_and_old_records(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"master.sqlite"
            # Open a previous database without the variant column.
            with sqlite3.connect(path) as db:
                db.execute("CREATE TABLE master(id TEXT PRIMARY KEY, request TEXT UNIQUE, serial TEXT, repeat_no INTEGER, part TEXT, model TEXT, operator TEXT, shift TEXT, started TEXT, ended TEXT, UNIQUE(serial,repeat_no))")
                db.execute("CREATE TABLE report(request TEXT PRIMARY KEY, test_id TEXT, captured TEXT, payload TEXT)")
                db.execute("CREATE TABLE gp_reference(request TEXT PRIMARY KEY, test_id TEXT, database_name TEXT, captured TEXT)")
                db.execute("INSERT INTO master VALUES('old','old-req','OLD',0,'','Legacy','Operator','A','2026-01-01T00:00:00+00:00',NULL)")
            r=Store(path,read_only=True)
            self.assertEqual(r.report_history({"variant":"CSC"}),[])
            self.assertIsNone(press_reports.inspection(r.detail("old"))["variant"])
            r.close()
            w=Store(path)
            self.assertIsNone(w.detail("old")["general"]["variant"])
            x=w.register("new","AB12","","Standard","Operator","A","CSC")
            self.assertEqual(x["variant"],"CSC")
            self.assertEqual(w.register("new","AB12","","Standard","Operator","A","CSC"),x)
            with self.assertRaises(ValueError):w.register("new","AB12","","Standard","Operator","A","Other")
            w.end(x["id"])
            result=press_reports.query_with_choices(w,{"variant":"CSC"})
            self.assertEqual(len(result["rows"]),1)
            self.assertEqual(result["rows"][0]["variant"],"CSC")
            self.assertEqual(result["choices"]["variant"],["CSC"])
            w.close()
            r=Store(path,read_only=True)
            self.assertEqual(r.detail(x["id"])["general"]["variant"],"CSC")
            r.close()

if __name__=="__main__":unittest.main()
