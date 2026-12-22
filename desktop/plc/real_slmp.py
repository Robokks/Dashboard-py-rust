"""Read actual configured PLC ranges. Hardware writes are initially disabled."""
import asyncio
import math
from copy import deepcopy
from .sim_plc import SimPLC,GROUPS,CONTROL,FLAGS,RESERVED,SIGNALS,HEARTBEAT_WORD_TYPES
from .tag_editor import compile_map, normalize_adapter_binding
from .plc_blocks import address,WIDTHS
from .plc_transactions import split_address, expand_serial_events
from .slmp import SLMP3E
from .group_quality import GroupAcquisition,compile_groups
from .digital_acquisition import format_device_address

REQUIRED={"sequence_on","bench_status","machine_mode","step","heartbeat","pc_command","pc_ack","request_id","popup_id","interlock_id"}
EVENTS={"pc_heartbeat","pc_ack","serial","part","model","timestamp","fault_reset"}

# SML physical PLC codes -> existing canonical Dashboard codes.
# Keep the raw PLC codes available for engineering diagnostics.
BENCH_STATUS_CODES={0:2,1:1,2:0,3:3}
MACHINE_MODE_CODES={0:2,1:0,3:3}

def control_integer(value):
    # REAL32 PLCs can store enum and Boolean feedback as exact integral floats.
    # Never truncate, round, or convert invalid values to zero.
    if type(value) is int:return value
    if type(value) is float and math.isfinite(value) and value.is_integer() and abs(value)<2**24:
        return int(value)
    return None

class RealPLC(SimPLC):
    real=True
    def __init__(self,mapping):
        self.mapping=normalize_adapter_binding(mapping);self.plan=compile_map(self.mapping,partial=True)
        self.memory={};self.write_guard=None;self.wire=None;self.wire_failure=None
        self.digital_cache=self.plan.digital.decode({},False);self.analog_cache=self.plan.analog.decode({},False)
        self.last_transfers=[];self.report_plans=self.compile_reports();self.aliases={};self.plc_resets_command=False;self.command_ack_required=True
        for row in self.mapping["rows"]:
            if row["sheet"]!="Telegram":continue
            name=row["name"];source=row["source"] or name
            if name in RESERVED or source in RESERVED:raise ValueError("Reserved Telegram binding")
            if source in ("pc_command_no_id","pc_command_no_ack"):
                self.plc_resets_command=True
                self.command_ack_required=source=="pc_command_no_id"
                source="pc_command"
            if source in self.aliases:raise ValueError("Duplicate Telegram source binding: "+source)
            self.aliases[source]=name
        self.validate_write_ranges()
        self.acquisition=GroupAcquisition(compile_groups(self))
    def validate_write_ranges(self):
        read_points=set(self.plan.analog.points)
        for p in (self.plan.telegram,self.plan.fault,*self.report_plans):
            if p is None:continue
            read_points.update(("D",address(p.start)+i) for i in range(p.count))
        for c in self.plan.digital.channels:read_points.add((c.device,c.point))
        for dev,start,count in self.plan.digital.arrays.values():read_points.update((dev,start+i) for i in range(count))
        occupied=set();events=set()
        for r in self.mapping["rows"]:
            if r["sheet"] not in (*GROUPS.values(),"PCWrite"):continue
            dev,start=split_address(r["address"]);kind=r["type"];n=r["count"]
            if (dev=="M")!=(kind=="boolean"):raise ValueError("M bits require Boolean; D words require numeric/string")
            length=(n+1)//2 if kind=="string" else n*WIDTHS.get(kind,1)
            if not 1<=length<=960 or start+length>1<<24:raise ValueError("Invalid write field range")
            keys={(dev,start+i) for i in range(length)}
            if occupied & keys or read_points & keys:raise ValueError("PC write overlaps a read range or another write field: "+r["address"])
            occupied.update(keys)
            if r["sheet"]=="PCWrite":
                source=r["source"] or r["name"]
                if source in events:raise ValueError("Duplicate PC write binding")
                events.add(source)
                if source=="adapter_selection" and (dev!="M" or kind!="boolean"):raise ValueError("adapter_selection requires an M Boolean field")
                if source=="serial_swapped" and (dev!="D" or kind!="string"):raise ValueError("serial_swapped requires a D STRING field (count in bytes)")
                if source=="pc_heartbeat" and (dev!="D" or kind not in HEARTBEAT_WORD_TYPES or n!=1):raise ValueError("pc_heartbeat requires D INT16/UINT16/INT32/UINT32/REAL32 count 1")
                if source=="pc_ack" and (dev!="D" or kind not in ("uint16","real32") or n!=1):raise ValueError("pc_ack requires D UINT16/REAL32 count 1")
    def commissioning_errors(self,barcode=None,*,popups=None):
        required=set(REQUIRED)
        if self.plc_resets_command:required-={"pc_ack","request_id","heartbeat"}
        # A popup ID is unnecessary only when no enabled popup uses that trigger.
        # None retains the conservative requirement for callers without a catalog.
        if popups is not None and not any(p.get('enabled',True) and p.get('trigger')=='popup_id' for p in popups):
            required.discard('popup_id')
        missing=required-set(self.aliases)
        errors=["Missing Telegram bindings: "+", ".join(sorted(missing))] if missing else []
        if self.plan.fault is None:errors.append("Fault array is not configured")
        fields={r["source"] or r["name"]:r for r in self.mapping["rows"] if r["sheet"]=="PCWrite"}
        required_events=set(EVENTS)
        if "serial_swapped" in fields:required_events.discard("serial")
        if self.plc_resets_command and not self.command_ack_required:
            required_events.discard("pc_ack")
            if "pc_ack" in fields:errors.append("Remove PCWrite pc_ack mapping in PLC-reset/no-ACK mode")
        if barcode and barcode.get("scan_order")=="serial":required_events-= {"part","model"}
        if barcode and barcode.get("combined_timestamp"):required_events.discard("timestamp")
        absent=required_events-set(fields)
        if absent:errors.append("Missing PCWrite bindings: "+", ".join(sorted(absent)))
        for source in REQUIRED & self.aliases.keys():
            field=next(f for f in self.plan.telegram.fields if f.name==self.aliases[source])
            if field.count!=1 or (field.kind=="real32" and source=="request_id"):errors.append("Invalid scalar control binding: "+source)
        for source in ("serial","serial_swapped","part","model","timestamp"):
            if source in fields and fields[source]["type"]!="string":errors.append(source+" requires configured ASCII string field")
        if "fault_reset" in fields and (fields["fault_reset"]["type"],fields["fault_reset"]["count"])!=("boolean",1):errors.append("fault_reset requires scalar M Boolean")
        return errors
    def prepare_events(self,values):
        if self.plc_resets_command and not self.command_ack_required and "pc_ack" in values:raise ValueError("PLC-reset mode forbids PC ACK writes")
        result=super().prepare_events(values)
        if [group for group,_ in result]!=list(expand_serial_events(self.mapping,values)):raise ValueError("Missing configured PC write event")
        return result
    def report(self,snapshot):
        if self.report_plans and self.acquisition.status["Report"]["quality"]!="good":
            raise ValueError("Report group readback unavailable")
        return {k:v for p in self.report_plans for k,v in p.decode([self.memory["D",address(p.start)+i] for i in range(p.count)]).items()}

class RealTransport:
    mode="SLMP TCP (real PLC)"
    broken=False
    process=None
    def __init__(self,host,port,timeout):
        self.client=SLMP3E(host,port,timeout,allow_write=False,physical=True)
        self.revision=0;self.lock=asyncio.Lock()
    async def start(self,binary=None):pass
    async def close(self):await self.client.close()
    async def exchange(self,action,plc):
        if action["action"] not in ("poll","ack","fault_ack"):raise ValueError("Machine control is owned by physical PLC")
        async with self.lock:
            plan=plc.plan
            acquisition=plc.acquisition
            if not any(acquisition.groups.values()):await self.client.connect()
            cache=await acquisition.acquire(self.client)
            status=acquisition.status
            def raw(group,block):
                return [cache["D",address(block.start)+i] for i in range(block.count)] if block and status[group]["quality"]=="good" else []
            words=raw("Telegram",plan.telegram);faults=raw("Fault",plan.fault)
            decoded=plan.telegram.decode(words) if words else {}
            fault_values=plan.fault.decode(faults)["faults"] if faults else []
            if faults and plan.fault.count==1:fault_values=[fault_values]
            # SML physical fault DB: both -1 and 0 are healthy. Normalize
            # only the logical fault array; preserve original signed feedback.
            raw_fault_values=fault_values
            fault_values=[-1 if v==0 else v for v in raw_fault_values]
            values={**decoded,**{k:decoded[n] for k,n in plc.aliases.items() if n in decoded}}
            # Process-value decoding is distinct from communication quality.
            for k in REQUIRED | FLAGS:
                if k in values:
                    n=control_integer(values[k])
                    values[k]=(bool(n) if n in (0,1) else None) if k in FLAGS else n
            raw_bench=values.get("bench_status") if "bench_status" in plc.aliases else None
            raw_mode=values.get("machine_mode") if "machine_mode" in plc.aliases else None
            if "bench_status" in plc.aliases:values["bench_status"]=BENCH_STATUS_CODES.get(raw_bench)
            if "machine_mode" in plc.aliases:values["machine_mode"]=MACHINE_MODE_CODES.get(raw_mode)
            connected=values.get("connected",True) if words else False
            control_valid=all(values.get(k) is not None for k in REQUIRED if k in plc.aliases)
            control_valid=control_valid and all(values.get(k) is not None for k in FLAGS if k in plc.aliases)
            self.revision+=1;plc.memory=cache
            plc.digital_cache=plan.digital.decode(cache)
            plc.analog_cache=plan.analog.decode(cache)
            for g,rows in {**plc.digital_cache,**plc.analog_cache}.items():
                if status[g]["quality"]!="good":
                    for row in rows:row.update(value=None,raw=None,quality=status[g]["quality"])
            digital_raw={g:{format_device_address(dev,start+i):cache.get((dev,start+i))
                           if status[g]["quality"]=="good" else None for i in range(count)}
                         for g,(dev,start,count) in plan.digital.arrays.items()}
            return {**{k:None for k in SIGNALS|CONTROL.keys()},**values,
                    "connected":connected,"plc_ready_flag":values.get("connected"),"control_values_valid":control_valid,
                    "tcp_connected":getattr(self.client,"connected",True),"data_available":any(s["quality"]=="good" for s in status.values()),
                    "faults_available":status["Fault"]["quality"]=="good","faults":fault_values,
                    "plc_fault_values":raw_fault_values,
                    "revision":self.revision,"telegram_words":words,"fault_words":faults,
                    "telegram_start":plan.telegram.start if plan.telegram else None,
                    "telegram_count":plan.telegram.count if plan.telegram else 0,
                    "telegram_values":decoded,"log_telegram_valid":bool(words),
                    "fault_start":plan.fault.start if plan.fault else None,
                    "fault_count":plan.fault.count if plan.fault else 0,
                    "digital_raw":digital_raw,
                    "plc_bench_status_code":raw_bench,"plc_machine_mode_code":raw_mode,
                    "mapped_tags":{**values,**decoded},"digital_io":plc.digital_cache,"analog_io":plc.analog_cache,
                    "io":{**plc.digital_cache,**plc.analog_cache}}

