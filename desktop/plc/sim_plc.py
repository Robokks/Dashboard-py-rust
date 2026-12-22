"""Simulator-only array acquisition and verified, atomic grouped memory writes.

Raw input blocks originate in Rust. Writable D/M memory is isolated in Python.
No network connection or physical device access exists in this adapter.
"""
from copy import deepcopy
from ..configuration import model_catalog
from ..configuration.dtlg_setup import AvailableValues
from datetime import datetime,timezone
from .tag_editor import compile_map, default_map, normalize_adapter_binding
from .digital_acquisition import format_device_address
from .plc_blocks import address, BlockPlan, WIDTHS
from .plc_transactions import plan_writes, write_verified, split_address, DownloadVerificationError, expand_serial_events

GROUPS = {"profile":"Recipe","setup":"SystemSetup","calibration":"Calibration","trip_limits":"TripLimits"}
# Synthetic addresses are for the demo only; not a site PLC address assignment.
DEMO_ROWS = [
    ("Recipe","profile_demo","D2000","int32",2,"profile"),
    ("SystemSetup","setup_demo","D2100","int32",2,"setup"),
    ("Calibration","calibration_demo","D2200","real32",2,"calibration"),
    ("TripLimits","minimum","D2300","real32",2,"minimum"),
    ("TripLimits","maximum","D2304","real32",2,"maximum"),
    ("TripLimits","enabled","M200","boolean",2,"enabled"),
    ("PCWrite","serial","D2400","string",100,"serial"),
    ("PCWrite","part","D2450","string",100,"part"),
    ("PCWrite","model","D2500","string",100,"model"),
    ("PCWrite","timestamp","D2550","string",32,"timestamp"),
    ("PCWrite","pc_ack","D2566","uint16",1,"pc_ack"),
    ("PCWrite","fault_reset","M250","boolean",1,"fault_reset"),
    ("PCWrite","pc_heartbeat","D2567","uint16",1,"pc_heartbeat"),
]
SIGNALS = {"lh_servo_position","lh_servo_velocity","rh_servo_position","rh_servo_velocity","speed","torque","pressure","temperature","power"}
# Synthetic Rust memory schema. Control fields may be decoded only at their
# canonical positions and checked against the simulator's authoritative state.
CONTROL = {
    "sequence_on":(30,"uint16"),
    "bench_status":(31,"uint16"),
    "machine_mode":(32,"uint16"),
    "heartbeat":(33,"uint16"),
    "step":(34,"uint16"),
    "interlock_id":(35,"uint16"),
    "popup_id":(36,"uint16"),
    "pc_command":(37,"uint16"),
    "pc_ack":(38,"uint16"),
    "connected":(39,"uint16"),
    "revision":(40,"uint64"),
    "request_id":(44,"uint64"),
    "elapsed_ms":(48,"uint64"),
    "rig_runtime_ms":(52,"uint64"),
    "cycle_time_ms":(56,"uint64"),
}
FLAGS={"sequence_on","connected"}
RESERVED={"faults","telegram_words","fault_words","report_data","mapped_tags","io","digital_io","analog_io"}

HEARTBEAT_WORD_TYPES = frozenset(("uint16", "int16", "uint32", "int32", "real32"))

def next_heartbeat(previous):
    return 0 if previous is None else (previous+1)%1001

def demo_map(profile):
    mapping=default_map(profile)
    mapping["rows"].extend(dict(zip(("sheet","name","address","type","count","source"),r)) for r in DEMO_ROWS)
    # Synthetic arrays are used only for demo profiles, not site address assignments.
    for group,start in (("DI",1000),("DO",1100)):
        names=profile.get("overview_io",{}).get(group,[])
        if names:
            mapping["blocks"][group.lower()]={"array_address":f"M{start}[{max(64,len(names))}]"}
            mapping["rows"].extend(dict(sheet=group,name=name,index=i,type="boolean",count=1,source="") for i,name in enumerate(names))
    # Demo AI channels reference the same raw Telegram registers, not separate acquisition.
    tags={t["id"]:t for t in profile.get("tags",[])}
    base=address(mapping["blocks"]["telegram"]["array_address"].split("[")[0])
    for r in list(mapping["rows"]):
        if r["sheet"]=="Telegram" and r["type"]=="real32" and r["count"]==1:
            mapping["rows"].append(dict(sheet="AI",name=tags.get(r["name"],{}).get("label",r["name"]),address=f'D{base+r["index"]}',type="real32",count=1,source=r["name"]))
    return mapping

class SimPLC:
    def __init__(self, mapping, memory=None):
        self.mapping=normalize_adapter_binding(mapping)
        self.plan=compile_map(self.mapping)
        t,f=self.plan.telegram,self.plan.fault
        # Rust demo has exactly these emulated ranges. Do not truncate the fault array.
        if not 1600<=address(t.start) or address(t.start)+t.count>1800:
            raise ValueError("Simulator Telegram must fit D1600[200]")
        if (f.start,f.count)!=("D1500",50):
            raise ValueError("Simulator requires the complete D1500[50] fault array")
        for field in t.fields:
            if field.name in RESERVED or field.name in SIGNALS and (field.kind!="real32" or field.count!=1):
                raise ValueError("Invalid mapped name or reserved simulator control field")
            if field.name in CONTROL:
                offset,kind=CONTROL[field.name]
                if (address(t.start)+field.offset,field.kind,field.count,field.word_order)!=(1600+offset,kind,1,"low_first"):
                    raise ValueError("Invalid reserved simulator control mapping")
        self.memory={} if memory is None else dict(memory)
        self.write_guard=None
        self.wire=None
        self.wire_failure=None
        self.digital_cache=self.plan.digital.decode({}, False)
        self.analog_cache=self.plan.analog.decode({},False)
        self.digital_overrides={}
        # No fabricated feedback: unmapped/unset simulation bits remain unavailable.
        self.last_transfers=[]
        self.report_plans=self.compile_reports()
        self.validate_write_ranges()

    def validate_write_ranges(self):
        occupied=set()
        event_sources=set()
        for row in self.mapping["rows"]:
            if row["sheet"] not in (*GROUPS.values(),"PCWrite"):
                continue
            device,start=split_address(row["address"])
            kind,n=row["type"],row["count"]
            if device=="M" and kind!="boolean" or device=="D" and kind=="boolean":
                raise ValueError("Boolean fields require M bit devices")
            length=(n+1)//2 if kind=="string" else n*WIDTHS.get(kind,1)
            if length>960:
                raise ValueError("Write field exceeds block limit; segment explicitly")
            if row["sheet"]=="PCWrite":
                key=row["source"] or row["name"]
                if key=="adapter_selection" and (device!="M" or kind!="boolean"):raise ValueError("adapter_selection requires an M Boolean field")
                if key=="serial_swapped" and (device!="D" or kind!="string"):
                    raise ValueError("serial_swapped requires a D STRING field (count in bytes)")
                if key=="pc_heartbeat" and (n!=1 or not ((device=="M" and kind=="boolean") or (device=="D" and kind in HEARTBEAT_WORD_TYPES))):
                    raise ValueError("PC heartbeat requires scalar D INT16/UINT16/INT32/UINT32/REAL32 (legacy M Boolean is not writable)")
                if key in event_sources:raise ValueError("Duplicate event binding")
                event_sources.add(key)
            if len(occupied)+length>100000:raise ValueError("Simulator mapping exceeds memory budget")
            keys={(device,start+i) for i in range(length)}
            if device=="D" and start<1800 and start+length>1500:
                raise ValueError("Write mapping overlaps read-only simulator input memory")
            if occupied.intersection(keys):
                raise ValueError("Overlapping simulator write fields")
            occupied.update(keys)

    def compile_reports(self):
        fields=[]
        for r in self.mapping["rows"]:
            if r["sheet"]!="Report":continue
            if r["type"] not in WIDTHS or not r["address"].startswith("D"):
                raise ValueError("Simulator report fields require numeric D-word data")
            start=address(r["address"]);length=WIDTHS[r["type"]]*r["count"]
            if length>960:raise ValueError("Report field exceeds block limit")
            fields.append((start,start+length,r))
        plans=[]
        for start,end,row in sorted(fields,key=lambda x:x[0]):
            item={k:row[k] for k in ("name","address","type","count")}
            if plans and start<plans[-1]["end"]:
                raise ValueError("Overlapping report fields")
            if plans and start==plans[-1]["end"] and end-plans[-1]["start"]<=960:
                plans[-1]["end"]=end;plans[-1]["fields"].append(item)
            else:plans.append({"start":start,"end":end,"fields":[item]})
        return [BlockPlan.compile({"start":f'D{p["start"]}',"count":p["end"]-p["start"],
                                  "word_order":"low_first","fields":p["fields"]}) for p in plans]

    def decode(self,snapshot):
        t=self.plan.telegram
        raw=snapshot["telegram_words"]
        if len(raw)!=200 or len(snapshot["fault_words"])!=50:
            raise ValueError("Incomplete simulator input arrays")
        offset=address(t.start)-1600
        decoded=self.plan.decode(raw[offset:offset+t.count],snapshot["fault_words"])
        # Never derive a control flag from an arbitrary field. In a full demo
        # map the same values are independently decoded and checked.
        for name in CONTROL.keys() & decoded.keys():
            if name in FLAGS:
                if decoded[name] not in (0,1):raise ValueError("Invalid simulator flag")
                decoded[name]=bool(decoded[name])
            if name in snapshot and decoded[name]!=snapshot[name]:
                raise ValueError("Raw simulator control value mismatch")
        # Publish DI/DO from the same acquired snapshot, never from a GUI request.
        self.digital_cache=self.plan.digital.simulator_snapshot(snapshot,self.memory,self.digital_overrides)
        cache=dict(self.memory)
        cache.update({("D",1600+i):v for i,v in enumerate(raw)})
        cache.update({("D",1500+i):v for i,v in enumerate(snapshot["fault_words"])})
        self.analog_cache=self.plan.analog.decode(cache,bool(snapshot.get("connected")))
        # An unassigned process signal is unavailable, not a fabricated zero.
        digital_raw={g:{format_device_address(dev,start+i):cache.get((dev,start+i))
                       if snapshot.get("connected") else None for i in range(count)}
                     for g,(dev,start,count) in self.plan.digital.arrays.items()}
        return {**snapshot,**{name:None for name in SIGNALS},**decoded,
                "telegram_start":"D1600","telegram_count":len(raw),
                "telegram_values":{k:v for k,v in decoded.items() if k!="faults"},
                "fault_start":"D1500","fault_count":len(snapshot["fault_words"]),
                "digital_raw":digital_raw,"mapped_tags":decoded,"digital_io":self.digital_cache,"analog_io":self.analog_cache,"io":{**self.digital_cache,**self.analog_cache}}

    def set_digital(self,request):
        if request=={"reset":True}:
            self.digital_overrides.clear();return
        if set(request)!={"group","name","value"} or type(request["value"]) is not bool:
            raise ValueError("Select a configured digital channel and Boolean value")
        c=next((c for c in self.plan.digital.channels if c.group==request["group"] and c.name==request["name"]),None)
        if c is None:raise ValueError("Channel is not in the active PLC map")
        self.digital_overrides[(c.device,c.point,c.bit)]=request["value"]

    def report(self,snapshot):
        result={}
        for plan in self.report_plans:
            raw=[]
            for i in range(address(plan.start),address(plan.start)+plan.count):
                if 1600<=i<1800:raw.append(snapshot["telegram_words"][i-1600])
                elif 1500<=i<1550:raw.append(snapshot["fault_words"][i-1500])
                elif ("D",i) in self.memory:raw.append(self.memory["D",i])
                else:raise ValueError("Report address is not populated in simulator memory")
            result.update(plan.decode(raw))
        return result

    def prepare(self,recipe,groups,*,events=None):
        if not isinstance(groups,list) or not groups or len(set(groups))!=len(groups):
            raise ValueError("Select unique download groups")
        operations=[]
        for group in groups:
            if group not in GROUPS or group not in recipe:
                raise ValueError("Unknown download group")
            fields=[r for r in self.mapping["rows"] if r["sheet"]==GROUPS[group]]
            if not fields:raise ValueError("No configured write fields for "+group)
            if group=="profile":
                owned=model_catalog.recipe_owned_sources(self.mapping,events or {})
                fields=[r for r in fields if (r["source"] or r["name"]) not in owned]
                if not fields:continue
            value=recipe[group]
            if group in ("setup","trip_limits") and isinstance(value,AvailableValues):
                fields=[r for r in fields if (r["source"] or r["name"]) not in value.skipped]
                if not fields:continue
            vals={}
            for row in fields:
                key=row["source"] or row["name"]
                if isinstance(value,dict):
                    if key not in value:raise ValueError("Missing recipe value: "+key)
                    vals[row["name"]]=value[key]
                elif len(fields)==1:
                    vals[row["name"]]=value
                else:raise ValueError("Named recipe values required for "+group)
            # Demo encoding is explicitly low-word-first ASCII, never assumed for hardware.
            encoded_fields=[{**r,"word_order":"low_first","encoding":"ascii","byte_order":"low_first"} for r in fields]
            operations.append((group,plan_writes(encoded_fields,vals)))
        return operations

    def prepare_events(self,values):
        operations=[]
        for name,value in expand_serial_events(self.mapping,values).items():
            if name in model_catalog.MODEL_EVENTS:
                model_catalog.require_bindings(self.mapping)
                fields=[model_catalog.binding_row(self.mapping,name)]
            else:
                fields=[r for r in self.mapping["rows"] if r["sheet"]=="PCWrite" and (r["source"] or r["name"])==name]
            if not fields:continue  # legacy drafts have no event binding
            row={**fields[0],"word_order":"low_first","encoding":"ascii",
                 "byte_order":"high_first" if name=="serial_swapped" else "low_first"}
            operations.append((name,plan_writes([row],{row["name"]:value},event=True)))
        return operations

    async def heartbeat(self,value):
        field=next((r for r in self.mapping["rows"] if r["sheet"]=="PCWrite" and (r["source"] or r["name"])=="pc_heartbeat"),None)
        if field is None:return False
        if field["type"] not in HEARTBEAT_WORD_TYPES or field["count"]!=1 or not field["address"].startswith("D"):
            raise ValueError("PC heartbeat requires scalar D INT16/UINT16/INT32/UINT32/REAL32; update legacy Boolean mapping")
        if type(value) is not int or not 0<=value<=1000:raise ValueError("PC heartbeat must be 0–1000")
        # Heartbeat is the sole write-only periodic operation. SLMP still
        # validates the write response; no follow-up register readback.
        operations=self.prepare_events({"pc_heartbeat":value})
        guard=getattr(self,"heartbeat_guard",None) or self.write_guard
        if guard:guard()
        for _,transfers in operations:
            for transfer in transfers:
                if guard:guard()
                if self.wire is not None:
                    try:await self.wire.write_block(transfer.address,transfer.payload)
                    except Exception:
                        if self.wire_failure:self.wire_failure()
                        raise
                else:
                    self.memory.update({(transfer.device,transfer.start+i):v for i,v in enumerate(transfer.payload)})
        return True

    async def download(self,recipe,groups,events=None,*,before_commit=None,guard=None):
        if not groups and not events:raise ValueError("Select download groups")
        operations=(self.prepare(recipe,groups,events=events) if groups else [])+self.prepare_events(events or {})
        skipped=[{"group":g,"address":r["address"],"count":r["count"],"verified":False,"status":"skipped",
                  "error":(r["source"] or r["name"])+": "+recipe[g].skipped[r["source"] or r["name"]]}
                 for g in groups if g in ("setup","trip_limits") and isinstance(recipe[g],AvailableValues)
                 for r in self.mapping["rows"] if r["sheet"]==GROUPS[g] and (r["source"] or r["name"]) in recipe[g].skipped]
        receipts=[{"group":group,"address":t.address,"count":len(t.payload),"verified":False,"status":"not_sent"}
                  for group,transfers in operations for t in transfers]
        for g in groups:
            value=recipe[g]
            if not isinstance(value,AvailableValues) or not value.padded:continue
            first=next((r for r in receipts if r["group"]==g),None)
            if first is not None:
                first["initialized_count"]=sum(r["count"]-value.padded[r["source"] or r["name"]]
                    for r in self.mapping["rows"] if r["sheet"]==GROUPS[g] and (r["source"] or r["name"]) in value.padded)
        try:
            result=await self.execute(operations, before_commit=before_commit, download_receipts=receipts,guard=guard,display_values=events)
            self.last_transfers=result+skipped
            return self.last_transfers
        except Exception as exc:
            if self.wire is None:
                for receipt in receipts:
                    if receipt["verified"]:receipt.update(status="not_committed",verified=False)
            self.last_transfers=receipts+skipped
            raise DownloadVerificationError(str(exc) or type(exc).__name__,self.last_transfers) from exc

    async def events(self,values,*,before_commit=None):
        return await self.execute(self.prepare_events(values), before_commit=before_commit,display_values=values)

    async def execute(self,operations,*,before_commit=None,download_receipts=None,guard=None,display_values=None):
        # Keep detailed diagnostic receipts even for individual event writes.
        # The public success receipt format stays compatible with existing clients.
        operations=[(group,tuple(transfers)) for group,transfers in operations]
        details=download_receipts if download_receipts is not None else [
            {"group":group,"address":t.address,"count":len(t.payload),"verified":False,"status":"not_sent"}
            for group,transfers in operations for t in transfers]
        display_values=expand_serial_events(self.mapping,display_values or {})
        for receipt,t in zip(details,(t for _,transfers in operations for t in transfers)):
            receipt.update(expected=list(t.payload[:16]),actual=None,
                           preview_truncated=len(t.payload)>16,
                           time=datetime.now(timezone.utc).isoformat())
            value=(display_values or {}).get(receipt["group"])
            if isinstance(value,(str,int,float,bool)):receipt["requested"]=value if not isinstance(value,str) else value[:100]
        try:
            result=await self._execute_verified(operations,before_commit=before_commit,download_receipts=details,guard=guard)
            if download_receipts is None:
                result=[{k:r[k] for k in ("group","address","count","verified")} for r in result]
                self.last_transfers=result
            return result
        except BaseException as exc:
            if self.wire is None:
                for receipt in details:
                    if receipt["verified"]:receipt.update(status="not_committed",verified=False)
            if details and all(r["status"]=="not_sent" for r in details):
                details[0]["error"]=str(exc) or type(exc).__name__
                details[0]["status"]="blocked"
            self.last_transfers=details
            raise
        finally:
            # Bounded in-memory history; no heartbeat entries or disk I/O.
            history=getattr(self,"write_history",[])
            self.write_history=(history+deepcopy(details))[-50:]

    async def _execute_verified(self,operations,*,before_commit=None,download_receipts=None,guard=None):
        guard=self.write_guard if guard is None else guard
        if guard:guard()
        if self.wire is not None:
            receipts=[]
            if before_commit:before_commit()
            async def wire_write(addr,payload):
                if guard:guard()
                if before_commit:before_commit()
                await self.wire.write_block(addr,payload)
            offset=0
            for group,transfers in operations:
                block_receipts=None if download_receipts is None else download_receipts[offset:offset+len(transfers)]
                # Exact readback remains mandatory for every non-ACK write.
                verifier=getattr(self,"ack_consumed_verifier",None) if group=="pc_ack" else None
                try:await write_verified(transfers,wire_write,self.wire.read_block,receipts=block_receipts,verify_consumed=verifier)
                except Exception:
                    if self.wire_failure:self.wire_failure()
                    raise
                receipts.extend(block_receipts if block_receipts is not None else [{"group":group,"address":t.address,"count":len(t.payload),"verified":True} for t in transfers])
                offset+=len(transfers)
            self.last_transfers=receipts
            return receipts
        # All operations are prevalidated before any simulated write.
        stage=dict(self.memory)
        receipts=[]
        async def write(addr,payload):
            if guard:guard()
            device,start=split_address(addr)
            stage.update({(device,start+i):v for i,v in enumerate(payload)})
        async def read(addr,count):
            device,start=split_address(addr)
            return tuple(stage[device,start+i] for i in range(count))
        offset=0
        for group,transfers in operations:
            block_receipts=None if download_receipts is None else download_receipts[offset:offset+len(transfers)]
            await write_verified(transfers,write,read,receipts=block_receipts)
            receipts.extend(block_receipts if block_receipts is not None else [{"group":group,"address":t.address,"count":len(t.payload),"verified":True} for t in transfers])
            offset+=len(transfers)
        if before_commit:
            before_commit()
        if guard:guard()
        self.memory=stage
        self.last_transfers=receipts
        return receipts

