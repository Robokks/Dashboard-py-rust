"""Optional serial byte-order destinations; no PLC connection required."""
import asyncio
import unittest
from types import SimpleNamespace
from desktop.plc.real_slmp import RealPLC
from desktop.plc.sim_plc import SimPLC,demo_map
from desktop.configuration.model_catalog import diagnostic_preview

def row(name,address,source,count=8,kind="string"):
    return dict(sheet="PCWrite",name=name,address=address,type=kind,count=count,source=source)

def real_map(both=True):
    return {"blocks":{}, "rows":([row("Serial","D7000","serial")] if both else [])+
            [row("Serial swap","D7010","serial_swapped"),
             row("ACK","D902","pc_ack",1,"real32")]}

class SerialByteSwapTests(unittest.TestCase):
    def test_normal_and_swapped_words(self):
        plc=RealPLC(real_map())
        operations=plc.prepare_events({"serial":"1234","pc_ack":1})
        self.assertEqual([g for g,_ in operations],["serial","serial_swapped","pc_ack"])
        self.assertEqual(operations[0][1][0].payload,(0x3231,0x3433,0,0))
        self.assertEqual(operations[1][1][0].payload,(0x3132,0x3334,0,0))
        self.assertEqual(operations[2][1][0].payload,(0,0x3f80))
        self.assertEqual(plc.prepare_events({"serial":"12345"})[1][1][0].payload,
                         (0x3132,0x3334,0x3500,0))
        with self.assertRaisesRegex(ValueError,"byte capacity"):
            plc.prepare_events({"serial":"123456789"})

    def test_swap_only_and_wire_readback(self):
        plc=RealPLC(real_map(False))
        missing=[e.split(": ",1)[1].split(", ") for e in plc.commissioning_errors() if e.startswith("Missing PCWrite bindings:")]
        self.assertFalse(any("serial" in names for names in missing))
        memory={}; calls=[]
        async def write(address,payload):
            calls.append(("write",address));memory[address]=tuple(payload)
        async def read(address,count):
            calls.append(("read",address));return memory[address]
        plc.wire=SimpleNamespace(write_block=write,read_block=read)
        receipts=asyncio.run(plc.events({"serial":"1234"}))
        self.assertEqual(calls,[("write","D7010"),("read","D7010")])
        self.assertEqual(memory["D7010"],(0x3132,0x3334,0,0))
        self.assertTrue(receipts[0]["verified"])
        self.assertEqual(plc.write_history[-1]["requested"],"1234")
        self.assertEqual(plc.write_history[-1]["expected"],plc.write_history[-1]["actual"])

    def test_mismatch_stops_before_ack(self):
        plc=RealPLC(real_map())
        memory={};calls=[]
        async def write(address,payload):
            calls.append(("write",address));memory[address]=tuple(payload)
        async def read(address,count):
            return (0,)*count if address=="D7010" else memory[address]
        plc.wire=SimpleNamespace(write_block=write,read_block=read)
        with self.assertRaisesRegex(RuntimeError,"readback mismatch"):
            asyncio.run(plc.events({"serial":"1234","pc_ack":1}))
        self.assertNotIn(("write","D902"),calls)

    def test_simulator_and_legacy_mapping(self):
        mapping=demo_map({})
        legacy=SimPLC(mapping)
        self.assertEqual(legacy.prepare_events({"serial":"1234"})[0][1][0].payload[:2],(0x3231,0x3433))
        mapping["rows"].append(row("Serial swap","D3000","serial_swapped"))
        simulator=SimPLC(mapping)
        self.assertEqual(simulator.prepare_events({"serial":"1234"})[1][1][0].payload[:2],(0x3132,0x3334))

    def test_diagnostic_preview_includes_swapped_register_words(self):
        mapping=real_map()
        mapping["rows"] += [row("Model","D4000","model_no",1,"real32"),
                            row("Program","D4002","drive_program_no",1,"real32")]
        plc=RealPLC(mapping)
        catalog={"write_to_plc":True,"selected":None,"models":[
            {"name":"Model A","model_no":1,"pattern":"12","match_mode":"master",
             "programs":[{"label":"Test 1","value":1}],"preferred":"Test 1"}]}
        preview=diagnostic_preview(catalog,"1234",{"serial_start":0,"serial_length":2},mapping,plc.prepare_events)
        self.assertEqual(preview["status"],"matched")
        self.assertEqual(preview["fields"][1],{"source":"serial_swapped","address":"D7010","value":"1234",
                                              "words":[0x3132,0x3334,0,0]})
        self.assertEqual(plc.memory,{})

    def test_wrong_data_type_is_rejected(self):
        mapping=real_map()
        mapping["rows"][1]["type"]="uint16"
        with self.assertRaisesRegex(ValueError,"serial_swapped requires"):
            RealPLC(mapping)

if __name__=="__main__":
    unittest.main()
