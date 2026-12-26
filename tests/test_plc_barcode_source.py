"""PLC scanner input, repeat registration and ACK regression tests (no hardware)."""
import asyncio
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

from desktop.configuration.settings import DEFAULTS, validate
from desktop.operator.plc_barcode import decode_words, uses_plc_barcode
from desktop.operator.workflow import PLCResetCommand, PopupManager
from desktop.plc.real_slmp import RealPLC
from desktop.storage.store import Store


def barcode_config():
    return {**DEFAULTS["barcode"], "scanner_source": "plc",
            "plc_barcode_address": "D6000", "plc_barcode_bytes": 8,
            "profile_download": False, "scan_order": "serial",
            "combined_timestamp": True, "serial_length": 2}


def words(serial, capacity, order="little"):
    raw = serial.encode("ascii").ljust((capacity+1)//2*2, b"\0")
    return tuple(int.from_bytes(raw[i:i+2], order) for i in range(0,len(raw),2))


class PlcBarcodeTests(unittest.TestCase):
    def test_configuration_and_legacy_defaults(self):
        old=deepcopy(DEFAULTS)
        for key in ("scanner_source","plc_barcode_address","plc_barcode_bytes","plc_barcode_byte_order"):
            old["barcode"].pop(key)
        self.assertFalse(uses_plc_barcode(validate(old)["barcode"]))
        settings={**old,"barcode":barcode_config()}
        self.assertTrue(uses_plc_barcode(validate(settings)["barcode"]))
        self.assertEqual(validate({**settings,"barcode":{**barcode_config(),"plc_barcode_address":" d1234 "}})["barcode"]["plc_barcode_address"],"D1234")
        for change in ({"plc_barcode_address":""},{"plc_barcode_address":"M99"},{"plc_barcode_bytes":0},
                       {"scan_order":"part_serial"},{"combined_timestamp":False},{"plc_barcode_byte_order":"unknown"}):
            with self.assertRaises(ValueError):validate({**settings,"barcode":{**barcode_config(),**change}})

    def test_ascii_byte_order_padding_and_invalid_data(self):
        self.assertEqual(decode_words(words("00123",7),7,"low_first"),"00123")
        self.assertEqual(decode_words(words("00123",7,"big"),7,"high_first"),"00123")
        self.assertEqual(decode_words(words("AB12\r\n",8),8,"low_first"),"AB12")
        for raw in ((0,0),(0x4141,), (0x0141,0), (65536,0)):
            with self.assertRaises(ValueError):decode_words(raw,4,"low_first")

    def test_plc_request_registers_repeat_and_writes_only_final_swapped_serial(self):
        from desktop.app import Runtime

        async def scenario(folder):
            r=Runtime.__new__(Runtime)
            r.lock=asyncio.Lock();r.real=True;r.virtual=True;r.error=None;r.session="qa"
            r.command_latch=PLCResetCommand();r.pending_ack=None;r.transfer_receipts=[]
            r.settings=SimpleNamespace(value={"barcode":barcode_config(),"popups":[]})
            r.sequence_actor="QA";r.sequence_operator=None;r.operator_context=None
            r.test=None;r.barcode=None;r.recipe=None;r.sim_writes={};r.component_identity={}
            r.audit=SimpleNamespace(add=lambda *args:None)
            r.telegram={"connected":True,"sequence_on":True,"bench_status":1,"faults":[-1],"pc_command":0}
            r.require_healthy_read=lambda:None;r.read_healthy=lambda:True;r.fault_feedback_good=lambda:True
            r.barcode_occurrence=None;r.scan_key=None;r.scan_fields={};r.popup_manager=PopupManager()
            r.scanner=SimpleNamespace(generation=None)
            r.store=Store(Path(folder)/"master.sqlite");r.shifts=SimpleNamespace(current=lambda:"A")
            model={"name":"CSC","model_no":1,"family":"Standard","variant":"CSC","pattern":"00","match_mode":"master",
                   "programs":[{"label":"Test 3","value":3}],"preferred":"Test 3","adapter_selection":[True,False]}
            r.models=SimpleNamespace(read=lambda:{"models":[model],"write_to_plc":True,"selected":None,"adapter_names":["A","B"]})
            r.sim_plc=RealPLC({"blocks":{"telegram":{"array_address":"D100[1]","word_order":"low_first"}},"rows":[
                dict(sheet="Telegram",name="Command",index=0,type="uint16",count=1,source="pc_command_no_id"),
                dict(sheet="PCWrite",name="Drive serial",address="D7000",type="string",count=12,source="serial_swapped"),
                dict(sheet="PCWrite",name="Model",address="D4000",type="real32",count=1,source="model_no"),
                dict(sheet="PCWrite",name="Program",address="D4002",type="real32",count=1,source="drive_program_no"),
                dict(sheet="PCWrite",name="Adapters",address="M600",type="boolean",count=2,source="adapter_selection"),
                dict(sheet="PCWrite",name="PC ACK",address="D902",type="real32",count=1,source="pc_ack")]})
            memory={"D6000":words("001234",8)};calls=[]
            async def write(addr,payload):calls.append(("write",addr,tuple(payload)));memory[addr]=tuple(payload)
            async def read(addr,count):calls.append(("read",addr,count));return memory[addr]
            async def db(fn,*args):
                value=fn(*args);calls.append(("db",fn.__name__,value.get("repeat_no") if isinstance(value,dict) else None));return value
            r.db=db;r.transport=SimpleNamespace(broken=False,client=SimpleNamespace(read_block=read))
            r.sim_plc.wire=SimpleNamespace(write_block=write,read_block=read)
            try:
                r.command_latch.observe(True,0);r.observe_prompts(r.telegram)
                await r.collect_plc_barcode()
                self.assertEqual(calls,[])  # no idle input read
                for repeat in (0,1):
                    r.telegram["pc_command"]=1;r.command_latch.observe(True,1);r.observe_prompts(r.telegram)
                    occurrence=r.barcode_occurrence
                    if repeat==0:
                        memory["D6000"]=(0,0,0,0)
                        await r.collect_plc_barcode()
                        self.assertEqual(r.scan_fields,{})
                        self.assertEqual(r.plc_barcode_status["state"],"error")
                        self.assertEqual(calls,[("read","D6000",4)])
                        self.assertEqual(r.store.db.execute("SELECT COUNT(*) FROM master").fetchone()[0],0)
                        r.plc_barcode_retry_at=0;memory["D6000"]=words("001234",8);calls.clear()
                    await r.collect_plc_barcode();await r.collect_plc_barcode()
                    self.assertEqual(r.scan_fields,{"serial":"001234"})
                    self.assertEqual(calls.count(("read","D6000",4)),1)
                    with self.assertRaisesRegex(ValueError,"PLC barcode changed"):
                        await r.action({"action":"barcode","occurrence":occurrence,"serial":"OTHER"},"QA")
                    await r.action({"action":"barcode","occurrence":occurrence,"serial":"001234"},"QA")
                    self.assertEqual(r.command_latch.status,"completed")
                    self.assertEqual(r.test["repeat_no"],repeat)
                    self.assertEqual(r.test["serial"],"001234")
                    self.assertEqual(r.test["variant"],"CSC")
                    self.assertEqual(memory["D7000"],words(f"001234_{repeat}",12,"big"))
                    self.assertEqual(memory["M600"],(True,False))
                    writes=[x[1] for x in calls if x[0]=="write"]
                    self.assertEqual(writes,["D4000","D4002","M600","D7000","D902"])
                    self.assertLess(calls.index(("db","register",repeat)),next(i for i,x in enumerate(calls) if x[:2]==("write","D7000")))
                    self.assertEqual(calls[-2][0:2],("write","D902"))
                    # Repeated UI submit or worker retry cannot allocate another master/ACK.
                    snapshot=list(calls)
                    with self.assertRaisesRegex(ValueError,"not armed or already processed"):
                        await r.action({"action":"barcode","occurrence":occurrence,"serial":"001234"},"QA")
                    self.assertEqual(calls,snapshot)
                    # Complete the old master and observe the next command occurrence.
                    r.store.end(r.test["id"]);r.test=None;r.cycle_master=None;r.cycle_component=None
                    r.cycle_generation=getattr(r,"cycle_generation",0)+1
                    r.telegram["pc_command"]=0;r.command_latch.observe(True,0);r.observe_prompts(r.telegram)
                    self.assertIsNone(r.barcode_occurrence);calls.clear()
                self.assertEqual(r.store.db.execute("SELECT COUNT(*) FROM master").fetchone()[0],2)
            finally:r.store.close()
        with tempfile.TemporaryDirectory() as folder:asyncio.run(scenario(folder))


if __name__=="__main__":
    unittest.main()
