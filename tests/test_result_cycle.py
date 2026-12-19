import asyncio, uuid, unittest
from datetime import datetime
from time import monotonic
from types import SimpleNamespace
from unittest.mock import Mock
from desktop.app import Runtime

class ResultCycleTests(unittest.IsolatedAsyncioTestCase):
    def make_runtime(self):
        r=object.__new__(Runtime)
        r.real=True; r.virtual=True; r.session="session"; r.test=None; r.barcode=None
        r.component_identity={}; r.identity_zero_active=False; r.cycle_component=None; r.cycle_master=None
        r.cycle_generation=0; r.cycle_reset_pending=False; r.sequence_actor="operator"; r.sequence_operator=None
        r.last_result_report=None; r.sequence_end_deadline=None; r.pending_ack=None
        r.command_error=None; r.read_healthy=lambda:True; r.plc_reset_mode=lambda:True
        r.command_latch=SimpleNamespace(status="pending"); r.lock=asyncio.Lock()
        r.audit=Mock(); r.logger=Mock()
        r.sim_plc=SimpleNamespace(report=lambda s:{"Overall":1,"Left":2,"Position":12.5},
            mapping={"rows":[{"sheet":"Report","name":"Overall","source":"overall_result"},{"sheet":"Report","name":"Left","source":"lh_result"},{"sheet":"Report","name":"Position","source":"lh_press_position"}]})
        r.saved={}; r.ended=[]; r.registered={}
        def report(key,uid,payload):
            if key in r.saved: assert r.saved[key][0]==uid
            else:r.saved[key]=(uid,payload)
        r.store=SimpleNamespace(report=report)
        async def db(fn,*args):return fn(*args)
        r.db=db; r.finish_test_record=r.ended.append
        async def register(key,component,actor,**kw):
            if key not in r.registered:r.registered[key]={"id":key,"serial":component[0],"repeat_no":0}
            return r.registered[key]
        r.register_master=register
        return r
    def verified(self,r):
        r.set_component_identity(("SER001","","Standard"),{"model_no":1,"program":"Test 11","program_value":3})
        r.cycle_barcode_key="barcode1"
    async def test_missing_timestamp_uses_verified_serial(self):
        r=self.make_runtime();self.verified(r)
        await r.save_datalog_report("report1",{},"operator")
        await r.save_datalog_report("report2",{},"operator")
        self.assertEqual(r.last_result_report["serial"],"SER001")
        self.assertEqual(r.saved["report1"][0],r.saved["report2"][0])
        self.assertEqual(len(r.registered),1)
        self.assertEqual(r.component_identity["drive_program_no"],3)
        self.assertEqual(r.last_result_report["values"]["lh_press_position"],12.5)
    async def test_fault_off_resume_preserves_master(self):
        r=self.make_runtime();self.verified(r)
        r.test={"id":"master1","serial":"SER001","repeat_no":2};r.update_identity_master(r.test)
        r.telegram={"connected":True,"sequence_on":False,"step":70,"bench_status":2,"faults":[10],"pc_command":0}
        r.observe_identity_reset(r.telegram)
        await r.finalize_stopped_sequence(r.telegram,True)
        r.sequence_end_deadline=monotonic()-10
        await r.finalize_stopped_sequence(r.telegram,False)
        self.assertEqual(r.test["id"],"master1")
        r.telegram.update(bench_status=0,faults=[])
        await r.finalize_stopped_sequence(r.telegram,False)
        self.assertEqual(r.test["id"],"master1")
        r.telegram.update(sequence_on=True,bench_status=1,faults=[],step=80)
        r.observe_identity_reset(r.telegram)
        await r.finalize_stopped_sequence(r.telegram,False)
        await r.save_datalog_report("report1",r.telegram,"operator")
        self.assertEqual(r.saved["report1"][0],"master1")
        self.assertEqual(r.ended,[])
    async def test_stop_late_report_and_new_cycle(self):
        r=self.make_runtime();self.verified(r)
        r.test={"id":"master1","serial":"SER001","repeat_no":2};r.update_identity_master(r.test)
        r.telegram={"connected":True,"sequence_on":False,"step":130,"bench_status":0,"faults":[],"pc_command":0}
        r.sequence_end_deadline=monotonic()-10
        await r.finalize_stopped_sequence(r.telegram,False)
        self.assertIsNone(r.test)
        await r.save_datalog_report("late",r.telegram,"operator")
        self.assertEqual(r.saved["late"][0],"master1")
        r.telegram.update(sequence_on=True,step=0)
        r.observe_identity_reset(r.telegram)
        await r.finalize_stopped_sequence(r.telegram,False)
        await r.save_datalog_report("new",r.telegram,"operator")
        self.assertTrue(r.last_result_report["serial"].startswith("DUMMY-"))
        self.assertNotEqual(r.saved["new"][0],"master1")
    async def test_rejected_scan_not_used(self):
        r=self.make_runtime();r.set_component_identity(("BAD","",""),rejected=True)
        await r.save_datalog_report("reject",{},"operator")
        self.assertTrue(r.last_result_report["serial"].startswith("DUMMY-"))


    async def test_dashboard_latched_until_timestamp(self):
        r=self.make_runtime();self.verified(r)
        await r.save_datalog_report("report1",{},"operator")
        self.assertEqual(r.dashboard_result_report["values"]["lh_press_position"],12.5)
        r.key=lambda:"timestamp2"
        r.observe_dashboard_timestamp({"connected":True,"pc_command":2})
        self.assertIsNone(r.dashboard_result_report)
        self.assertEqual(r.last_result_report["request"],"report1")
        await r.save_datalog_report("report1",{},"operator")
        self.assertIsNone(r.dashboard_result_report)
        await r.save_datalog_report("report2",{},"operator")
        self.assertEqual(r.dashboard_result_report["request"],"report2")
        r.observe_dashboard_timestamp({"connected":True,"pc_command":2})
        self.assertEqual(r.dashboard_result_report["request"],"report2")

    async def test_timestamp_race_does_not_repopulate_dashboard(self):
        r=self.make_runtime();self.verified(r)
        original=r.db
        async def db(fn,*args):
            result=await original(fn,*args)
            if fn==r.store.report:r.reset_dashboard_result(("timestamp","new"))
            return result
        r.db=db
        await r.save_datalog_report("report1",{},"operator")
        self.assertIsNone(r.dashboard_result_report)
        self.assertEqual(r.last_result_report["request"],"report1")

    async def test_failed_database_save_does_not_publish_dashboard_result(self):
        r=self.make_runtime();self.verified(r)
        def fail(*args):raise RuntimeError("database failed")
        r.store.report=fail
        with self.assertRaisesRegex(RuntimeError,"database failed"):
            await r.save_datalog_report("report1",{},"operator")
        self.assertIsNone(getattr(r,"dashboard_result_report",None))

if __name__=="__main__":unittest.main()
