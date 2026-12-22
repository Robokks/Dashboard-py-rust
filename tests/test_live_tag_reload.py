"""Read-only live-map activation regression checks (no hardware or GUI)."""
import asyncio
import unittest
from types import SimpleNamespace
from desktop.plc.real_slmp import RealPLC, RealTransport
from desktop.plc.map_reload import apply_real_map, MapReloadBlocked
from desktop.operator.workflow import PLCResetCommand, PopupManager


def mapping(start):
    return {"blocks":{"telegram":{"array_address":f"D{start}[3]","word_order":"low_first"}},"rows":[
        dict(sheet="Telegram",name="Sequence",source="sequence_on",index=0,type="uint16",count=1),
        dict(sheet="Telegram",name="Command",source="pc_command_no_id",index=1,type="uint16",count=1),
        dict(sheet="Telegram",name="Bench",source="bench_status",index=2,type="uint16",count=1)]}


class ReadOnlyPLC:
    connected=True
    allow_write=True
    def __init__(self):
        self.memory={"D1600":[0,0,0],"D1700":[0,0,0]}
        self.reads=[];self.writes=[]
    async def read_block(self,address,count):
        self.reads.append((address,count))
        if address not in self.memory:raise OSError("unavailable address")
        return self.memory[address][:count]
    async def write_block(self,address,payload):
        self.writes.append((address,payload))
        raise AssertionError("Map reload must not write to the PLC")


def runtime(*,enabled=True,old=None):
    plc=old or RealPLC(mapping(1600))
    client=ReadOnlyPLC();client.allow_write=enabled
    transport=RealTransport.__new__(RealTransport)
    transport.client=client;transport.revision=0;transport.lock=asyncio.Lock()
    r=SimpleNamespace(sim_plc=plc,transport=transport,test=None,pending_ack=None,
        telegram={"sequence_on":False,"pc_command":0},logger=SimpleNamespace(
            queue=SimpleNamespace(unfinished_tasks=0),status=lambda:{"state":"idle","regular":None,"critical":None}),
        remember_write_approval=enabled,last_good_read=1,restore_write_on_start=False,
        command_latch=PLCResetCommand(),display_config="old display",io_diagnostics=SimpleNamespace(plans={"old":1}),
        acknowledged_faults=set(),scanner=SimpleNamespace(generation=None),popup_manager=PopupManager(),
        settings=SimpleNamespace(value={"popups":[]}),map_revision=0)
    def invalidate():
        client.allow_write=False;r.last_good_read=None
        r.restore_write_on_start=r.remember_write_approval;r.command_latch.invalidate()
    r.invalidate_read=invalidate
    r.require_healthy_read=lambda:None;r.require_communication_write=lambda:None
    r.verify_consumed_ack=lambda:None;r.invalidate_write=invalidate
    return r


class LiveMapTests(unittest.TestCase):
    def test_verified_swap_and_no_writes(self):
        r=runtime();old=r.sim_plc;candidate=RealPLC(mapping(1700));saved=[]
        self.assertTrue(asyncio.run(apply_real_map(r,candidate,"new display",saved.append)))
        self.assertIs(r.sim_plc,candidate)
        self.assertEqual(saved,[candidate.mapping])
        self.assertEqual(r.transport.client.reads,[("D1600",3),("D1700",3)])
        self.assertEqual(r.transport.client.writes,[])
        self.assertEqual(r.telegram["telegram_start"],"D1700")
        self.assertEqual(r.display_config,"new display")
        self.assertEqual(r.io_diagnostics.plans,{})
        self.assertEqual(r.map_revision,1)
        self.assertIsNot(old,r.sim_plc)
        self.assertFalse(r.transport.client.allow_write)
        self.assertTrue(r.restore_write_on_start)
        self.assertIsNone(r.last_good_read)
        self.assertEqual(r.command_latch.status,"waiting_zero")

    def test_adapter_write_mapping_activated_without_plc_write(self):
        from desktop.configuration.model_catalog import adapter_binding
        r=runtime();config=mapping(1600)
        config["rows"].append(dict(sheet="PCWrite",name="Adapters",
            source="adapter_selection",address="M861",type="boolean",count=6))
        saved=[]
        self.assertIsNone(adapter_binding(r.sim_plc.mapping))
        self.assertTrue(asyncio.run(apply_real_map(r,RealPLC(config),"new",saved.append)))
        self.assertEqual(adapter_binding(r.sim_plc.mapping)["address"],"M861")
        self.assertEqual(adapter_binding(r.sim_plc.mapping)["count"],6)
        self.assertEqual(saved,[r.sim_plc.mapping])
        self.assertEqual(r.transport.client.writes,[])

    def test_candidate_read_failure_retains_old_map_and_disk(self):
        r=runtime();old=r.sim_plc;saved=[]
        with self.assertRaisesRegex(MapReloadBlocked,"New PLC map readback failed"):
            asyncio.run(apply_real_map(r,RealPLC(mapping(1800)),"new",saved.append))
        self.assertIs(r.sim_plc,old);self.assertEqual(saved,[])
        self.assertEqual(r.map_revision,0);self.assertEqual(r.display_config,"old display")
        self.assertTrue(r.restore_write_on_start)
        self.assertFalse(r.transport.client.allow_write)

    def test_running_sequence_or_pending_command_blocks(self):
        for feedback in ([1,0,1],[0,6,0]):
            r=runtime();r.transport.client.memory["D1600"]=feedback
            saved=[]
            with self.assertRaises(MapReloadBlocked):
                asyncio.run(apply_real_map(r,RealPLC(mapping(1700)),"new",saved.append))
            self.assertEqual(saved,[])
            self.assertEqual(r.transport.client.reads,[("D1600",3)])
            self.assertEqual(r.map_revision,0)

    def test_logger_delay_and_pending_ack_block_before_probe(self):
        for field,value in (("pending_ack","pending"),("test",{"id":"test"})):
            r=runtime();setattr(r,field,value)
            with self.assertRaises(MapReloadBlocked):
                asyncio.run(apply_real_map(r,RealPLC(mapping(1700)),"new",lambda m:None))
            self.assertEqual(r.transport.client.reads,[])
        r=runtime();r.logger.status=lambda:{"state":"recording","critical":"2026.tdms"}
        with self.assertRaises(MapReloadBlocked):
            asyncio.run(apply_real_map(r,RealPLC(mapping(1700)),"new",lambda m:None))
        self.assertEqual(r.transport.client.reads,[])

    def test_persistence_failure_keeps_previous(self):
        r=runtime();old=r.sim_plc
        def fail(_):raise OSError("disk error")
        with self.assertRaisesRegex(OSError,"disk error"):
            asyncio.run(apply_real_map(r,RealPLC(mapping(1700)),"new",fail))
        self.assertIs(r.sim_plc,old);self.assertEqual(r.map_revision,0)

    def test_manual_write_disable_preserved(self):
        r=runtime(enabled=False)
        asyncio.run(apply_real_map(r,RealPLC(mapping(1700)),"new",lambda _:None))
        self.assertFalse(r.remember_write_approval)
        self.assertFalse(r.restore_write_on_start)
        self.assertFalse(r.transport.client.allow_write)

    def test_repair_unreadable_old_map_when_writes_already_inhibited(self):
        r=runtime(enabled=False)
        del r.transport.client.memory["D1600"]
        asyncio.run(apply_real_map(r,RealPLC(mapping(1700)),"new",lambda _:None))
        self.assertEqual(r.map_revision,1)
        self.assertFalse(r.transport.client.allow_write)

    def test_first_map_and_candidate_active_are_checked(self):
        r=runtime(old=RealPLC({"blocks":{},"rows":[]}))
        saved=[]
        asyncio.run(apply_real_map(r,RealPLC(mapping(1700)),"new",saved.append))
        self.assertEqual(r.transport.client.reads,[("D1700",3)])
        self.assertEqual(len(saved),1)
        r=runtime();r.transport.client.memory["D1700"]=[1,0,1]
        with self.assertRaises(MapReloadBlocked):
            asyncio.run(apply_real_map(r,RealPLC(mapping(1700)),"new",lambda _:None))
        self.assertEqual(r.map_revision,0)


if __name__=="__main__":
    unittest.main()
