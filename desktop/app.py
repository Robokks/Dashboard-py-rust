"""Simulator orchestration and read-only monitoring API; no real PLC credentials."""
import asyncio,os,sys,uuid
from pathlib import Path
from contextlib import asynccontextmanager, closing
from concurrent.futures import ThreadPoolExecutor
from fastapi import FastAPI,HTTPException,WebSocket,WebSocketDisconnect
from fastapi.responses import FileResponse, RedirectResponse
from .configuration.profile import load_profile
from .configuration.data_layout import DataLayout, selected_layout_mode
from .storage import open_storage
from .storage import connection as database_connection
from functools import partial
from fastapi.staticfiles import StaticFiles
from .plc.transport import Transport
from .diagnostics.probes import Probes
from .configuration.settings import Settings
from .configuration.shifts import ShiftSchedule
from .configuration.operators import OperatorRoster, OperatorSessions
from .security.auth import Accounts
from .security.native_sessions import DashboardDelegation
from .recording.logging_engine import LoggingEngine
from .recording import automatic_outputs
from .operator.workflow import choose_recipe, PopupManager, sequence_available, PLCResetCommand
from .operator.popup_config import normalize_popups, MEDIA_TYPES, operator_popup, resolve_media, validate_button_binding, validate_popup_bindings
from .security.audit import Audit
from .recording import viewers, press_reports, report_exports, report_paths, servo_curves
from fastapi import Request, Response, Depends
from fastapi.responses import JSONResponse
import sqlite3
from starlette.middleware.trustedhost import TrustedHostMiddleware
from .operator.barcode import BarcodeReader
from .operator import plc_barcode
from .operator.production_timing import ProductionTiming
from .configuration import model_catalog, adapter_workbook
from .diagnostics.resources import ResourceMonitor
from .configuration.display_config import DisplayConfig, parameter_catalog
from .plc.io_diagnostics import IODiagnostics
from .plc.tag_workbook import import_tags, export_tags, validate_tags
from .plc.tag_editor import MappingDraft
from .plc.tag_group_workbook import export_group, import_group
from .configuration.download_sources import load_sources, save_sources, retrieve
from .configuration import recipe_profiles
from .plc.plc_engineering import load_connection, save_connection, export_plc_map, import_plc_map
from .plc.sim_plc import SimPLC, demo_map, next_heartbeat
from .plc.plc_transactions import DownloadVerificationError
from .plc.virtual_slmp import VirtualTransport
from .plc.real_slmp import RealPLC,RealTransport
from .plc.map_reload import apply_real_map, require_quiescent, idle_feedback, MapReloadBlocked
from .plc.plc_engineering import validate_connection
from .operator.fault_catalog import FaultCatalog, import_catalog
from .recording.fault_history import date_bounds, history_row, capture_context, summarize_faults, observation_time
from .operator.popup_workbook import MAX_BYTES as POPUP_MAX_BYTES, import_popups, template_csv, export_popups
from .security.project_lock import ProjectLock
from .security.demo_license import demo_mode, require_valid as require_demo_license
from datetime import datetime, timezone
from time import monotonic
ROOT=Path(getattr(sys,"_MEIPASS",Path(__file__).resolve().parents[1]))
class Runtime:
    def __init__(self):
        self.transport=Transport();self.probes=Probes();self.lock=asyncio.Lock()
        self.map_lock=asyncio.Lock();self.map_revision=0
        self.dbpool=ThreadPoolExecutor(max_workers=1);self.session=uuid.uuid4().hex
        self.last_good_read=None;self.heartbeat_due=0.0;self.pc_heartbeat=None;self.heartbeat_status="waiting"
        self.restore_write_on_start=False;self.remember_write_approval=False
        self.telegram={};self.test=None;self.barcode=None;self.faults=set();self.error=None;self.acknowledged_faults=set()
        self.popup_manager = PopupManager()
        self.command_latch=PLCResetCommand()
        self.barcode_occurrence = None
        self.plc_barcode_status={"state":"idle","serial":None,"read_at":None,"error":None}
        self.plc_barcode_retry_at=0
        self.component_identity={};self.identity_zero_active=False
        self.cycle_component=None;self.cycle_master=None;self.cycle_operator=None;self.cycle_actor=None
        self.cycle_reset_pending=False;self.cycle_generation=0;self.last_result_report=None;self.cycle_interrupted=False
        self.dashboard_result_report=None;self.dashboard_result_epoch=0;self.dashboard_timestamp_key=None
        self.profile=load_profile(ROOT)
        self.backend=os.getenv("DASHBOARD_DB_BACKEND","sqlite").lower()
    async def db(self,fn,*args):
        with self.probes.measure("Database","DB."+getattr(fn,"__name__","OPEN_STORAGE").upper(),self.key()):
            return await asyncio.get_running_loop().run_in_executor(self.dbpool,fn,*args)
    def plc_reset_mode(self):
        return bool(getattr(self,"real",False) and getattr(getattr(self,"sim_plc",None),"plc_resets_command",False))
    def plc_reset_ack_mode(self):
        return self.plc_reset_mode() and self.sim_plc.command_ack_required
    def datalog_available(self,telegram):
        """Final report requests may arrive during fault/abort or after sequence-off."""
        return (telegram.get("connected") is True and telegram.get("pc_command")==6
                and telegram.get("bench_status") in (0,1,2) and telegram.get("sequence_on") in (True,False)
                and not getattr(self,"cycle_reset_pending",False)
                and not (getattr(self,"sequence_end_deadline",None) is not None and telegram.get("sequence_on") is True))

    def datalog_block_reason(self, telegram):
        """Explain an unserviced command 6 without changing its ACK policy."""
        if telegram.get("pc_command")!=6:return None
        if not self.auto_commands:return "Data log blocked: automatic command service disabled"
        if not self.writes_enabled():return "Data log blocked: PLC writes not enabled"
        if not self.read_healthy():return "Data log blocked: fresh PLC feedback unavailable"
        if self.real and not self.fault_feedback_good():return "Data log blocked: fresh fault feedback unavailable"
        if self.plc_reset_mode():
            status=self.command_latch.status
            if status=="completed":return None
            if status=="failed":return self.command_error or "Data log failed; inspect the event trace before retrying"
            if status=="waiting_zero":
                return "Data log blocked: PLC command was not armed (waiting for zero)"
        if not self.datalog_available(telegram):return "Data log blocked: sequence state is unavailable or belongs to a new cycle"
        return None

    def command_available(self,telegram,command):
        return self.datalog_available(telegram) if command==6 else sequence_available(telegram)

    def require_plc_command_occurrence(self, token, command):
        self.require_healthy_read()
        if (self.command_latch.token!=token or self.command_latch.status!="executing"
                or self.telegram.get("pc_command")!=command or not self.command_available(self.telegram,command)
                or not self.fault_feedback_good()):
            raise ValueError("PLC command changed or fault feedback unavailable; ACK inhibited")
    def key(self):
        if self.plc_reset_mode():return self.session+":"+str(self.command_latch.token)
        return self.session+":"+str(self.telegram.get("request_id",0))
    async def start(self):
        data=Path(os.getenv("DASHBOARD_DATA",str(Path.home()/".dashboard-sim")));data.mkdir(parents=True,exist_ok=True)
        data=data/self.profile["id"];data.mkdir(parents=True,exist_ok=True)
        self.data=data
        self.virtual=False;self.real=False;self.operator_actor=None;self.operator_context=None;self.operator_token=None;self.sequence_operator=None
        self.project_lock=ProjectLock(data);self.project_lock.acquire()
        mode=selected_layout_mode()
        # Honor an existing organized project even for older callers setting only DASHBOARD_DATA.
        if (data/".data-layout-v1").exists() and "DASHBOARD_DATA_LAYOUT" not in os.environ:mode="auto"
        self.layout=DataLayout.open(data,mode)
        folder=self.layout.folder
        self.settings=Settings(folder("settings"));self.models=model_catalog.ModelCatalog(folder("settings"));self.model_selection_revision=0;self.shifts=ShiftSchedule(folder("settings"));self.operators=OperatorRoster(folder("settings"));self.operator_sessions=OperatorSessions();self.accounts=Accounts(folder("security"));self.audit=Audit(folder("audit"));self.native_delegation=DashboardDelegation(self.accounts)
        self.fault_catalog=FaultCatalog(folder("faults"),self.profile.get("faults",{}))
        self.recipe=None;self.sim_writes={}
        self.mapping_file=MappingDraft(folder("plc")/'sim-active-map.json',self.profile)
        connection=load_connection(folder("plc")/"plc-connection.json")
        if demo_mode(ROOT) and (connection["engine"]!="internal" or os.getenv("DASHBOARD_VIRTUAL_PLC")=="1"):
            raise RuntimeError("Demo edition supports the internal simulator only")
        self.running_connection=connection
        self.fault_scope=connection["engine"]+":"+str(connection["slmp"]["ip"])+":"+str(connection["slmp"]["port"])
        self.fault_observed=None;self.fault_gap=True
        self.real=connection["engine"]=="real_slmp"
        self.virtual=self.real or connection["engine"]=="virtual_slmp" or os.getenv("DASHBOARD_VIRTUAL_PLC")=="1"
        if self.real:
            approved=MappingDraft(folder("plc")/"real-active-map.json",self.profile,partial=True)
            self.sim_plc=RealPLC(approved.load())
        else:self.sim_plc=SimPLC(self.mapping_file.load() if self.mapping_file.path.exists() else demo_map(self.profile))
        # Default ON on every launch for the administrator-saved real PLC map.
        # Legacy approval files do not control the connection.
        self.remember_write_approval=bool(self.real and approved.path.is_file())
        self.restore_write_on_start=self.remember_write_approval
        self.display_config=DisplayConfig(folder("display"),self.profile,parameter_catalog(self.profile,self.sim_plc.mapping,real=self.real))
        self.sim_plc.write_guard=self.require_healthy_read
        self.sim_plc.heartbeat_guard=self.require_communication_write
        if self.real:self.sim_plc.ack_consumed_verifier=self.verify_consumed_ack
        if self.virtual:
            port=connection["slmp"]["port"]
            self.transport=RealTransport(connection["slmp"]["ip"],port,connection["timeout_ms"]/1000) if self.real else VirtualTransport("127.0.0.1",port,connection["timeout_ms"]/1000)
            self.sim_plc.wire=self.transport.client
            self.sim_plc.wire_failure=self.invalidate_write if self.real else self.invalidate_read
            self.profile={**self.profile,"poll_ms":connection["poll_ms"]}
        self.production_timing=ProductionTiming()
        self.io_diagnostics=IODiagnostics(folder("plc")/"io-diagnostics.json",self.sim_plc,self.profile)
        self.transfer_receipts=[];self.pending_ack=None;self.sequence_end_deadline=None
        self.auto_commands=os.getenv("DASHBOARD_AUTO_COMMANDS","1")!="0"
        self.sequence_actor=None;self.sequence_operator=None;self.command_error=None;self.command_retries=0
        self.ack_retries=0;self.restarts=0
        config_root=folder("settings")
        pending=database_connection.load(config_root,pending=True)
        self.db_config=pending or database_connection.load(config_root)
        self.backend=self.db_config["backend"]
        if demo_mode(ROOT) and self.backend!="sqlite":raise RuntimeError("Demo edition requires local SQLite")
        self.store=await self.db(partial(open_storage,rollover_mb=self.db_config["rollover_mb"]),folder("database")/"sim.sqlite",self.backend)
        if self.backend=="sqlite":
            interrupted=await self.db(self.store.interrupt_open)
            if interrupted:self.audit.add("system","abandoned simulator tests closed",{"count":interrupted,"reason":"startup recovery; no PLC replay"})
        self.logger=await asyncio.to_thread(LoggingEngine,folder("logs"),self.settings)
        self.automatic_outputs=automatic_outputs.AutomaticOutputs(
            folder("settings"),data,folder("logs"),data/"reports",
            lambda:open_storage(folder("database")/"sim.sqlite",self.backend,read_only=True,rollover_mb=self.db_config["rollover_mb"]),
            lambda:bool(self.telegram.get("sequence_on") is False and self.read_healthy() and not self.test
                        and self.logger.status()["state"]=="idle" and self.logger.queue.unfinished_tasks==0),
            synthetic=not self.real,archive_ready=self.regular_archive_ready)
        binary="dashboard-core.exe" if os.name=="nt" else "dashboard-core"
        default=ROOT/("bin" if getattr(sys,"frozen",False) else "core/target/release")/binary
        self.binary=os.getenv("DASHBOARD_CORE",str(default))
        await self.transport.start(self.binary)
        self.scanner=BarcodeReader(self.settings);self.resources=ResourceMonitor(data);self.resource_data={}
        self.scan_fields={};self.scan_key=None;self.fault_tasks=set();self.fault_pending=set();self.db_error=None;self.last_poll=None;self.poll_overruns=0;self.poll_interval=0
        self.task=asyncio.create_task(self.poll());self.resource_task=asyncio.create_task(self.monitor())
        if pending:database_connection.activate(config_root,pending)
        self.command_task=asyncio.create_task(self.process_commands())
    def regular_archive_ready(self):
        # Use canonical status after real PLC decoding (raw SML idle code 2).
        # Archive is maintenance work, never a machine-control operation.
        return automatic_outputs.machine_idle_for_archive(
            self.telegram, healthy=self.read_healthy(),
            fault_feedback=self.fault_feedback_good(),
            busy=bool(self.test or self.pending_ack),
            logger_idle=self.logger.status()["state"]=="idle" and self.logger.queue.unfinished_tasks==0)

    def group_quality(self):
        if not self.real:return None
        return self.sim_plc.acquisition.snapshot(self.transport.client.connected,max(0.5,3*self.profile["poll_ms"]/1000))

    def read_healthy(self):
        # On real hardware, SLMP read freshness is independent of any mapped
        # application-ready flag. That flag remains a separate write interlock.
        if self.real:
            groups=self.group_quality()
            link_ok=bool(not self.sim_plc.acquisition.cycle_failed and self.telegram.get("data_available") and all(g["quality"] in ("good","not_configured") for g in groups.values()))
        else:link_ok=self.telegram.get("connected")
        return bool(self.last_good_read is not None and link_ok and not self.error and not self.transport.broken and monotonic()-self.last_good_read<=max(0.5,3*self.profile["poll_ms"]/1000))

    def plc_online(self):
        # Communication indication, independent of machine state and group quality.
        # Do not treat a socket that has never answered as an online PLC.
        if not self.real:return self.read_healthy()
        client=self.transport.client
        tick=getattr(client,"last_response_tick",None)
        timeout=max(0.5,3*self.profile["poll_ms"]/1000,client.timeout+self.profile["poll_ms"]/1000)
        return bool(client.connected and tick is not None and monotonic()-tick<=timeout)

    def control_ready(self):
        return self.read_healthy() and self.telegram.get("connected") is True and (not self.real or self.telegram.get("control_values_valid") is True and self.telegram.get("bench_status")!=3)

    def writes_enabled(self):
        return not self.real or self.transport.client.allow_write

    def write_configuration_issues(self):
        if not self.real:return []
        # Optional workflow bindings must never disable the communication channel.
        issues=[]
        folder=self.layout.folder("plc")
        saved=MappingDraft(folder/"real-active-map.json",self.profile,partial=True)
        try:
            if not saved.path.exists() or saved.load()!=self.sim_plc.mapping:
                issues.append("Save the real PLC tag map to apply it")
            if load_connection(folder/"plc-connection.json")!=self.running_connection:
                issues.append("Restart Dashboard after changing real PLC communication settings")
        except (OSError,ValueError,TypeError,KeyError):
            issues.append("Saved PLC configuration cannot be verified")
        return issues

    def write_commissioning_issues(self,*,automatic=False):
        if not self.real:return []
        issues=self.write_configuration_issues()
        if not self.read_healthy():issues.append("PLC read groups are not healthy")
        return issues

    def write_commissioning_warnings(self):
        if not self.real:return []
        warnings=[]
        if "popup_id" not in self.sim_plc.aliases and any(p.get("enabled",True) and p.get("trigger")=="popup_id" for p in self.settings.value["popups"]):
            warnings.append("Popup ID unmapped: ID-triggered popups unavailable; other workflows unaffected")
        if self.telegram.get("bench_status")==2 or any(x!=-1 for x in self.telegram.get("faults",[])):
            warnings.append("Machine fault active; machine-operation protections remain active")
        return warnings

    def arm_commissioned_writes(self):
        self.transport.client.allow_write=True
        self.remember_write_approval=True
        self.restore_write_on_start=False

    def revoke_write_approval(self):
        if not self.real:return
        self.transport.client.allow_write=False
        self.restore_write_on_start=False;self.remember_write_approval=False
        self.command_latch.invalidate()

    def restore_commissioned_writes(self):
        if not self.restore_write_on_start or not self.remember_write_approval:return
        if self.write_commissioning_issues(automatic=True):return
        self.transport.client.allow_write=True
        self.restore_write_on_start=False
        self.audit.add("system","Verified PLC write access restored after healthy read",True)

    def invalidate_read(self):
        if hasattr(self,"production_timing"):self.production_timing.invalidate()
        self.command_latch.invalidate()
        self.last_good_read=None;self.heartbeat_status="blocked"
        if self.real:
            self.transport.client.allow_write=False
            self.restore_write_on_start=self.remember_write_approval

    def invalidate_write(self):
        # Pause on an unconfirmed write, but keep the connection preference.
        # The command occurrence latch prevents replay of an expired request.
        self.invalidate_read()

    def require_communication_write(self):
        if not self.read_healthy():
            if self.real:self.invalidate_read()
            raise ValueError("PLC read communication unhealthy; PC writes inhibited")
        if not self.writes_enabled():raise ValueError("Real PLC write access is disabled or awaiting healthy communication")

    def require_healthy_read(self):
        self.require_communication_write()
        if self.real and not self.control_ready():
            raise ValueError("PLC control operation inhibited by invalid control feedback or emergency stop")

    def configuration_download_block_reason(self):
        if not self.read_healthy():return "PLC communication unavailable"
        if not self.writes_enabled():return "PLC write access unavailable"
        if not self.real:return ""
        # Configuration transfers are separate from machine operation commands.
        # A mapped PLC-owned permit can explicitly authorize a transfer during
        # SEQ ON, including a sequence waiting for revised parameters.
        if "configuration_download_ready" in self.sim_plc.aliases:
            permit=self.telegram.get("configuration_download_ready")
            if type(permit) in (bool,int,float) and permit==1:return ""
            return "PLC configuration download permission not active"
        # Legacy maps may download at a stopped sequence, including faults and
        # E-stop. Never assume an absent permit authorizes a live transfer.
        if self.telegram.get("sequence_on") is False and self.telegram.get("bench_status") in (0,2,3):
            return ""
        return "Live download requires PLC configuration_download_ready permission"

    def require_configuration_download(self):
        self.require_communication_write()
        reason=self.configuration_download_block_reason()
        if reason:raise ValueError(reason)

    async def selected_recipe(self,name,groups,*,model_events=None):
        recipe=self.settings.value["recipes"].get(name)
        if recipe is None:raise ValueError("Unknown profile")
        paths=load_sources(self.layout.folder("downloads")/"download-sources.json",self.settings.value["recipes"]).get(name,{})
        resolved=await asyncio.to_thread(retrieve,recipe,paths,groups,self.sim_plc.mapping)
        if "profile" in groups and isinstance(resolved["profile"],dict):
            expected=set(recipe_profiles.fields(self.sim_plc.mapping))
            owned=model_catalog.recipe_owned_sources(self.sim_plc.mapping,model_events or {})
            missing=expected-set(resolved["profile"])-owned
            unmapped=set(resolved["profile"])-expected
            if missing or unmapped:
                raise ValueError("Profile parameters must exactly match active Recipe tag sources. Missing: "+", ".join(sorted(missing))+"; unmapped: "+", ".join(sorted(unmapped)))
        return resolved

    def set_component_identity(self,component,matched=None,*,rejected=False):
        """Display-only identity, independent of the active database record."""
        serial,part,model=component
        self.component_identity={"serial":serial,"part":part,"model":model,
                                 "variant":matched.get("variant") if matched and not rejected else None,
                                 "model_no":-1 if rejected else (matched["model_no"] if matched else None),
                                 "drive_program_no":matched.get("program_value") if matched and not rejected else None,
                                 "drive_program_name":matched.get("program") if matched and not rejected else None,
                                 "adapter_selection":list(matched["adapter_selection"]) if matched and not rejected and "adapter_selection" in matched else None,
                                 "repeat_no":None,"repeat":None}
        if rejected:
            self.component_identity["model"]="Rejected"
            self.cycle_component=None;self.cycle_master=None
        else:
            self.cycle_component=component
            self.cycle_operator=getattr(self,"sequence_operator",None)
            self.cycle_actor=getattr(self,"sequence_actor",None)

    def update_identity_master(self,record):
        # A late database response for the old cycle must not restore a display
        # which was intentionally cleared at the next step-zero entry.
        identity=getattr(self,"component_identity",{})
        if not identity or identity.get("serial")!=record.get("serial"):return
        if getattr(self,"cycle_component",None):self.cycle_master=record
        repeat=record.get("repeat_no",record.get("repeat"))
        self.component_identity={**identity,"repeat_no":repeat,"repeat":repeat}

    def observe_identity_reset(self,telegram):
        """Clear once on entry to Sequence ON + Step 0, never on abort/off."""
        if not self.read_healthy() or not telegram.get("connected"):return
        step=telegram.get("step");seq=telegram.get("sequence_on")
        if type(seq) is not bool or type(step) not in (int,float):return
        zero=seq and step==0
        if zero and not getattr(self,"identity_zero_active",False):
            self.component_identity={}
            self.cycle_component=None;self.cycle_master=None;self.cycle_operator=None;self.cycle_actor=None
            self.cycle_generation=getattr(self,"cycle_generation",0)+1
            self.cycle_barcode_key=None;self.cycle_interrupted=False
            self.cycle_reset_pending=bool(getattr(self,"virtual",False))
        self.identity_zero_active=zero

    def reset_dashboard_result(self,request_key):
        """Clear the operator result panel once per timestamp occurrence."""
        if getattr(self,"dashboard_timestamp_key",None)==request_key:return
        self.dashboard_timestamp_key=request_key
        self.dashboard_result_epoch=getattr(self,"dashboard_result_epoch",0)+1
        self.dashboard_result_report=None

    def observe_dashboard_timestamp(self,telegram):
        # Read-only presentation action; no PLC ACK or machine-control changes.
        if self.read_healthy() and telegram.get("connected") and telegram.get("pc_command")==2:
            self.reset_dashboard_result(("timestamp",self.key()))

    def observe_command_latch(self):
        if self.plc_reset_mode():
            command=self.telegram.get("pc_command")
            # A fresh zero-to-6 transition is valid during a fault. Other
            # nonzero commands are still invalidated by active faults.
            valid=self.control_ready() and self.writes_enabled() and self.fault_feedback_good() and (command in (0,6) or all(x==-1 for x in self.telegram.get("faults",[])))
            self.command_latch.observe(valid,command)

    async def exchange(self,action):
        """Capture telemetry at a named probe point; store only complete responses."""
        with self.probes.measure("PLC","PLC."+action["action"].upper(),self.key()):
            if self.virtual:self.telegram=await self.transport.exchange(action,self.sim_plc)
            else:
                snapshot=await self.transport.exchange(action)
                self.telegram=self.sim_plc.decode(snapshot)
            if self.real:
                if not self.telegram.get("data_available"):self.invalidate_read()
                elif action["action"]=="poll":self.last_good_read=monotonic();self.error=None
                if not self.read_healthy():self.invalidate_read()
                elif action["action"]=="poll":self.restore_commissioned_writes()
            elif not self.telegram.get("connected"):self.invalidate_read()
            elif action["action"]=="poll":self.last_good_read=monotonic();self.error=None
            self.observe_command_latch()
            self.observe_identity_reset(self.telegram)
            self.observe_dashboard_timestamp(self.telegram)
            if self.fault_feedback_good():
                self.acknowledged_faults.intersection_update(set(self.telegram.get("faults",[]))-{-1})
            self.observe_prompts(self.telegram if not self.real or self.control_ready() and self.telegram.get("faults_available") and not self.sim_plc.commissioning_errors(self.settings.value["barcode"],popups=[]) else {})
        return self.telegram
    def observe_prompts(self, telegram):
        if self.plc_reset_mode() and telegram.get("pc_command")==1 and self.command_latch.status not in ("pending","executing","failed"):
            telegram={**telegram,"pc_command":None}
        self.popup_manager.observe(self.settings.value, telegram)
        key = self.key() if self.popup_manager.barcode_active else None
        if key != self.scan_key:
            if self.pending_ack == (self.scan_key, 1) and not sequence_available(telegram):
                self.pending_ack = None
                self.barcode = None
            self.barcode_occurrence = uuid.uuid4().hex if key else None
            self.scan_key = key
            if key:self.command_error=None
            self.scan_fields = {}
            self.scan_attempt=0;self.barcode_rejection=None
            self.scanner.generation = self.barcode_occurrence
            self.plc_barcode_retry_at=0
            if key:self.plc_barcode_status={"state":"waiting","serial":None,"read_at":None,"error":None}
            elif hasattr(self,"plc_barcode_status"):self.plc_barcode_status={**self.plc_barcode_status,"state":"idle","error":None}
    def require_barcode_occurrence(self, occurrence):
        if self.error or self.transport.broken or not occurrence or occurrence != self.barcode_occurrence:
            raise ValueError("Barcode request changed or is unavailable")
    async def recover_simulator(self):
        """A process restart invalidates old request IDs. Never replay obsolete writes."""
        async with self.lock:
            if not self.transport.broken:return
            self.observe_prompts({})
            await self.transport.close()
            old=self.test
            self.test=None;self.barcode=None;self.recipe=None;self.sequence_actor=None;self.sequence_operator=None;self.sequence_end_deadline=None
            self.component_identity={};self.identity_zero_active=False
            self.cycle_component=None;self.cycle_master=None;self.cycle_operator=None;self.cycle_actor=None;self.cycle_reset_pending=False
            self.cycle_generation=getattr(self,"cycle_generation",0)+1;self.cycle_interrupted=False
            self.session=uuid.uuid4().hex;self.scanner.generation=None
            self.last_good_read=None;self.heartbeat_due=0.0;self.pc_heartbeat=None;self.heartbeat_status="waiting"
            self.sim_plc=SimPLC(self.sim_plc.mapping);self.sim_plc.write_guard=self.require_healthy_read;self.transfer_receipts=[];self.sim_writes={};self.pending_ack=None
            self.scan_fields={};self.scan_key=None;self.faults.clear();self.acknowledged_faults.clear()
            self.logger.submit({**self.telegram,"sequence_on":False,"connected":False},old)
            if old:
                try:await self.db(self.store.end,old["id"])
                except Exception:self.db_error="Interrupted test could not be closed"
            await self.transport.start(self.binary)
            self.restarts+=1
            self.telegram={}
            self.audit.add("system","simulator restarted","Previous sequence interrupted; no command replay")
    async def process_commands(self):
        """Automatic command service, independent of the display and polling loop."""
        prior=None;attempts=0
        while True:
            await asyncio.sleep(.1)
            s=self.telegram
            cmd=s.get("pc_command",0)
            if cmd==6:
                reason=self.datalog_block_reason(s)
                if reason:
                    self.command_error=reason
                    continue
            elif isinstance(self.command_error,str) and self.command_error.startswith("Data log blocked:"):
                self.command_error=None
            if not self.auto_commands or not self.writes_enabled() or (cmd!=6 and not self.sequence_actor):continue
            if cmd==6:
                if not self.datalog_available(s):continue
            elif not s.get("connected") or not s.get("sequence_on") or s.get("bench_status") in (2,3):continue
            if self.plc_reset_mode() and not self.command_latch.pending(cmd):continue
            key=(self.key(),cmd,self.barcode_occurrence if cmd==1 else None,getattr(self,"model_selection_revision",0) if cmd==1 else 0,getattr(self,"scan_attempt",0) if cmd==1 else 0)
            if key!=prior:
                prior=key;attempts=0;self.command_retries=0
                if not (cmd==1 and getattr(self,"barcode_rejection",None)):self.command_error=None
            if attempts>=5:continue
            workflow=self.settings.value["barcode"]
            if cmd==1 and self.barcode_occurrence and not workflow["scanner_enabled"]:
                if getattr(self,"barcode_rejection",None):continue
                action={"action":"barcode","occurrence":self.barcode_occurrence,"serial":workflow["default_serial"]}
            elif cmd==1 and self.scan_fields.get("serial"):
                if workflow["scan_order"]=="part_serial" and not self.scan_fields.get("part"):continue
                action={"action":"barcode","occurrence":self.barcode_occurrence,**self.scan_fields}
            elif cmd==2 and self.barcode:action={"action":"timestamp"}
            elif cmd==6:action={"action":"datalog"}
            else:continue
            if cmd==1:action["scan_attempt"]=key[4]
            try:
                await self.action(action,self.sequence_actor or "system")
                self.command_error=None
            except model_catalog.BarcodeRejected:
                continue  # rejected serial already verified; await a fresh scan or manual entry
            except Exception as exc:
                # A manual action may have completed this request during lock acquisition.
                if (self.telegram.get("pc_command")!=cmd or self.key()!=key[0]
                        or cmd==1 and (self.barcode_occurrence!=key[2] or getattr(self,"scan_attempt",0)!=key[4])):continue
                attempts+=1;self.command_retries=attempts;self.command_error=str(exc) or type(exc).__name__
                self.audit.add(self.sequence_actor or "system","PC command failed",{"command":cmd,"attempt":attempts,"error":self.command_error})
                await asyncio.sleep(min(2,.2*attempts))
    async def monitor(self):
        while True:
            try:self.resource_data=await asyncio.to_thread(self.resources.read)
            except Exception:self.resource_data={"error":"Resource sampling failed"}
            await asyncio.sleep(1)
    async def save_fault(self,fid,snapshot):
        try:await self.db(self.store.fault,fid,snapshot);self.faults.add(fid)
        except Exception as e:self.db_error=type(e).__name__
        finally:self.fault_pending.discard(fid)
    def finish_test_record(self,uid):
        # Queue durably before closing the master; the worker checks ended and
        # final datalog independently before producing files.
        try:self.automatic_outputs.enqueue(uid)
        except Exception as exc:self.automatic_outputs.metric(error="Cannot queue automatic output: "+str(exc))
        self.store.end(uid)

    def collect_barcode_scans(self):
        # The serial worker has already framed the bytes and bound them to a request.
        if self.lock.locked():return  # retain queued scans while the current transfer is in flight
        event=self.scanner.take()
        while event:
            generation,value=event
            self.audit.add("system","Barcode scanner received",{"value":value,"request_active":generation is not None})
            if self.settings.value["barcode"]["scanner_enabled"] and not plc_barcode.uses_plc_barcode(self.settings.value["barcode"]) and generation is not None and generation==self.barcode_occurrence and value:
                field="part" if self.settings.value["barcode"]["scan_order"]=="part_serial" and "part" not in self.scan_fields else "serial"
                if field not in self.scan_fields:self.scan_fields[field]=value
            event=self.scanner.take()
    async def collect_plc_barcode(self):
        """Read ASCII only for the current barcode request; never consume idle or stale data."""
        workflow=self.settings.value["barcode"]
        occurrence=self.barcode_occurrence
        if (not plc_barcode.uses_plc_barcode(workflow) or not occurrence or self.scan_fields.get("serial")
                or self.lock.locked() or not self.read_healthy()
                or self.telegram.get("pc_command")!=1 or monotonic()<getattr(self,"plc_barcode_retry_at",0)):
            return
        if self.plc_reset_mode() and not self.command_latch.pending(1):return
        # Retry invalid/empty input at a bounded rate without delaying normal polling.
        self.plc_barcode_retry_at=monotonic()+0.5
        async with self.lock:
            try:
                client=getattr(self.transport,"client",None)
                if client is None:raise ValueError("PLC barcode source requires an SLMP connection")
                size=workflow["plc_barcode_bytes"]
                words=await client.read_block(workflow["plc_barcode_address"],(size+1)//2)
                serial=plc_barcode.decode_words(words,size,workflow["plc_barcode_byte_order"])
                if (not self.read_healthy() or occurrence!=self.barcode_occurrence
                        or self.telegram.get("pc_command")!=1):return
                # Wrong-model rescan: do not repeatedly reject the same held PLC buffer.
                if serial==(getattr(self,"barcode_rejection",None) or {}).get("serial"):
                    self.plc_barcode_status={"state":"waiting","serial":serial,"read_at":datetime.now(timezone.utc).isoformat(),"error":"Waiting for corrected barcode"}
                    return
                self.scan_fields["serial"]=serial
                self.plc_barcode_status={"state":"received","serial":serial,"read_at":datetime.now(timezone.utc).isoformat(),"error":None}
                self.audit.add("system","PLC barcode received",{"serial":serial,"request":self.key(),"address":workflow["plc_barcode_address"]})
            except (OSError,EOFError,TimeoutError,ValueError,RuntimeError) as exc:
                if occurrence==self.barcode_occurrence:
                    self.plc_barcode_status={"state":"error","serial":None,"read_at":None,"error":str(exc) or type(exc).__name__}

    async def finalize_stopped_sequence(self,telegram,was_running):
        """Retire active logging without losing the verified cycle association."""
        if not telegram.get("connected"):return
        new_cycle=getattr(self,"cycle_reset_pending",False)
        faulted=telegram.get("bench_status")==2 or any(x not in (-1,0) for x in telegram.get("faults",[]))
        if faulted and (self.test or getattr(self,"cycle_component",None)):self.cycle_interrupted=True
        elif telegram.get("sequence_on") is True and not faulted:self.cycle_interrupted=False
        if telegram.get("sequence_on") is False and was_running:
            self.sequence_end_deadline=monotonic()+5.0 if self.test else monotonic()
        deadline=getattr(self,"sequence_end_deadline",None)
        if not new_cycle:
            if deadline is None:return
            if telegram.get("sequence_on") is True:
                # Resume at a nonzero step, e.g. after resetting a fault.
                self.sequence_end_deadline=None
                return
            if telegram.get("sequence_on") is not False:return
            if telegram.get("pc_command")==6 and self.test:
                completed=self.plc_reset_mode() and self.command_latch.status=="completed"
                if not completed:return
            elif faulted or getattr(self,"cycle_interrupted",False):
                return
            elif monotonic()<deadline:return
        async with self.lock:
            current=self.telegram
            if not current.get("connected"):return
            new_cycle=getattr(self,"cycle_reset_pending",False)
            if not new_cycle:
                if current.get("sequence_on") is True:
                    self.sequence_end_deadline=None
                    return
                if current.get("sequence_on") is not False:return
                if current.get("pc_command")==6 and self.test:
                    if not (self.plc_reset_mode() and self.command_latch.status=="completed"):return
                elif getattr(self,"cycle_interrupted",False) or current.get("bench_status")==2 or any(x not in (-1,0) for x in current.get("faults",[])):return
            self.logger.submit(current,self.test)
            if self.test:await self.db(self.finish_test_record,self.test["id"])
            self.test=None;self.barcode=None if new_cycle else getattr(self,"cycle_component",None);self.pending_ack=None;self.sequence_actor=None;self.sequence_operator=None
            self.sequence_end_deadline=None
            self.cycle_reset_pending=False

    async def poll(self):
        previous_event_state={}
        while True:
            start=monotonic()
            if self.last_poll is not None:self.poll_interval=(start-self.last_poll)*1000
            self.last_poll=start
            # A live map swap must wait for the ENTIRE previous poll, including its logging.
            async with self.map_lock:
                try:
                    # Transport serializes individual PLC transactions; database operations do not own it.
                    was_running=bool(self.telegram.get("sequence_on"))
                    s=await self.exchange({"action":"poll","dt_ms":self.profile["poll_ms"]})
                    if hasattr(self,"production_timing"):
                        timing_valid=self.read_healthy()
                        self.production_timing.observe(
                            s.get("sequence_on") if timing_valid else None,
                            s.get("bench_status") if timing_valid else None,
                            max(0.5,3*self.profile["poll_ms"]/1000))
                    if self.virtual and s["connected"]:
                        await self.finalize_stopped_sequence(s,was_running)
                        if s["sequence_on"] and not self.sequence_actor:
                            if self.operator_token and not self.accounts.identify(self.operator_token):
                                self.operator_actor=None;self.operator_context=None;self.operator_token=None
                            self.sequence_actor=self.operator_actor
                            self.sequence_operator=self.operator_context.copy() if self.operator_context else None
                    if not self.read_healthy():self.invalidate_read()
                    elif not self.writes_enabled():self.heartbeat_status="read-only"
                    elif not self.lock.locked():
                        async with self.lock:
                            if self.read_healthy():
                                try:
                                    next_value=next_heartbeat(self.pc_heartbeat)
                                    if await self.sim_plc.heartbeat(next_value):self.pc_heartbeat=next_value;self.heartbeat_status="writing"
                                    else:self.heartbeat_status="unmapped"
                                except (ValueError,RuntimeError) as exc:self.heartbeat_status=str(exc)
                    if (s["connected"] if not self.real else self.group_quality()["Fault"]["quality"]=="good") and s.get("faults_available",True):
                        active={x for x in s["faults"] if x not in (-1,0)}
                        if active!=self.fault_observed or self.fault_gap:
                            stamp=observation_time()
                            snapshots={fid:capture_context(s,fid,self.fault_catalog.value,self.test,
                                (self.sequence_operator or {}).get("name") or self.sequence_actor,self.shifts.current()) for fid in active}
                            try:
                                await self.db(self.store.sync_faults,self.fault_scope,snapshots,stamp,self.fault_gap)
                                self.fault_observed=active;self.fault_gap=False;self.faults=active.copy()
                            except Exception as e:
                                self.db_error=type(e).__name__;self.fault_gap=True
                    else:self.fault_gap=True
                    self.collect_barcode_scans()
                    await self.collect_plc_barcode()
                    # Logging is read-only; retain valid Telegram data even when another group fails.
                    self.logger.submit(s,self.test)
                    self.error=None
                except asyncio.CancelledError:raise
                except Exception as e:
                    self.fault_gap=True
                    self.error=str(e);self.invalidate_read()
                    self.logger.submit({"sequence_on":None,"connected":False,"log_telegram_valid":False},self.test)
                    self.observe_prompts({})
                    if self.transport.broken:
                        await asyncio.sleep(.5)
                        try:await self.recover_simulator()
                        except Exception as recovery:self.error=type(recovery).__name__
            # Event transitions only; never persist the telegram or heartbeat samples.
            connected=bool(self.telegram.get("connected")) and not bool(self.error)
            state={"PLC connection":connected}
            if connected:
                state.update({"PC command":self.telegram.get("pc_command"),"Sequence active":self.telegram.get("sequence_on")})
            for event,value in state.items():
                if event not in previous_event_state or previous_event_state[event]!=value:
                    self.audit.add("system",event,{"previous":previous_event_state.get(event),"value":value})
                    previous_event_state[event]=value
            if not connected:
                previous_event_state.pop("PC command",None)
                previous_event_state.pop("Sequence active",None)
            remaining=self.profile["poll_ms"]/1000-(monotonic()-start)
            if remaining<0:self.poll_overruns+=1
            await asyncio.sleep(max(0,remaining))
    async def action(self,a,actor="Demo operator",*,operator=None):
        """Validate the active request and perform commit-before-ACK."""
        async with self.lock:
            name=a.get("action")
            if self.virtual and name in {"start","stop","fault","clear_fault","connect","request","popup","interlock","inject_ack_failure","clear_popup"}:
                raise ValueError("Machine control belongs to the connected PLC")
            if self.virtual and name=="barcode" and not self.sequence_actor:
                self.sequence_actor=actor;self.sequence_operator={**operator,"account":actor} if operator else self.operator_context.copy() if self.operator_context and self.operator_context.get("account")==actor else None
            s=self.telegram
            if name in {"barcode","timestamp","datalog"}:
                self.require_healthy_read()
                if getattr(self,"cycle_reset_pending",False):raise ValueError("Previous cycle closing; waiting for new cycle initialization")
                cycle_generation=getattr(self,"cycle_generation",0)
                expected={"barcode":1,"timestamp":2,"datalog":6}[name]
                if self.error or not self.command_available(s,expected) or s.get("pc_command")!=expected:raise ValueError("No matching active request")
                if self.real and not self.fault_feedback_good():raise ValueError("Fresh fault feedback required for automatic commands")
                scan_occurrence = self.barcode_occurrence if name == "barcode" else None
                if name == "barcode":
                    self.require_barcode_occurrence(a.get("occurrence", scan_occurrence))
                    if a.get("scan_attempt",getattr(self,"scan_attempt",0))!=getattr(self,"scan_attempt",0):raise ValueError("Barcode attempt changed; scan again")
                request=(self.key(),expected)
                workflow=self.settings.value["barcode"]
                matched_model=None
                model_events={}
                download_profile=workflow["profile_download"] if name=="barcode" else False
                if name=="barcode":
                    plc_source=plc_barcode.uses_plc_barcode(workflow)
                    if plc_source:
                        serial=self.scan_fields.get("serial","")
                        if not serial:raise ValueError("Waiting for barcode from PLC")
                        if a.get("serial") not in (None,"",serial):
                            raise ValueError("PLC barcode changed; wait for the current request")
                        if not any(r["sheet"]=="PCWrite" and (r["source"] or r["name"])=="serial_swapped" for r in self.sim_plc.mapping["rows"]):
                            raise ValueError("Map serial_swapped in Tag config → PLC write")
                        # Validate minimum output size before any model transfer or master registration.
                        self.sim_plc.prepare_events({"serial_swapped":f"{serial}_0"})
                    else:
                        serial=workflow["default_serial"] if not workflow["scanner_enabled"] else str(a.get("serial","")).strip()
                    serial_only=workflow["scan_order"]=="serial"
                    component=(serial,"" if serial_only else str(a.get("part","")).strip(),"" if serial_only else str(a.get("model","")).strip())
                    if not serial or any(len(x)>100 for x in component) or (not serial_only and not component[1]):
                        raise ValueError("Valid serial and configured component fields required")
                    # Perform catalog matching before any physical register changes.
                    catalog=getattr(self,"models",None)
                    try:
                        catalog_value=catalog.read() if catalog else None
                        matched_model=model_catalog.match_serial(catalog_value,serial,workflow) if catalog_value else None
                        if matched_model:
                            if catalog_value["write_to_plc"]:
                                model_events=model_catalog.plc_values(matched_model,self.sim_plc.mapping)
                                download_profile=download_profile and model_catalog.legacy_profile_required(self.sim_plc.mapping,model_events)
                            component=(component[0],component[1],matched_model.get("family",matched_model["model"]))
                    except model_catalog.BarcodeRejected as exc:
                        # Never overwrite an already prepared/registered component.
                        if self.pending_ack==request or self.test:
                            raise ValueError("An accepted barcode is already registered; wait for the next request") from exc
                        if catalog_value and not catalog_value["write_to_plc"]:
                            self.barcode=None;self.recipe=None
                            self.set_component_identity((serial,"",""),rejected=True)
                            self.scan_fields={}
                            self.scan_attempt=getattr(self,"scan_attempt",0)+1
                            self.barcode_rejection={"serial":serial,"message":str(exc),"attempt":self.scan_attempt}
                            self.command_error=str(exc)
                            raise
                        rejected={"model_no":-1} if plc_source else {"serial":serial,"model_no":-1}
                        self.sim_plc.prepare_events(rejected)
                        def still_current():
                            self.require_healthy_read()
                            self.require_barcode_occurrence(scan_occurrence)
                            if self.key()!=request[0] or self.telegram.get("pc_command")!=1 or not sequence_available(self.telegram):
                                raise ValueError("Barcode request changed before rejection transfer")
                        still_current()
                        reject_token=self.command_latch.claim(1) if self.plc_reset_mode() else None
                        try:
                            def reject_guard():
                                still_current()
                                if reject_token:self.require_plc_command_occurrence(reject_token,1)
                            self.transfer_receipts=await self.sim_plc.events(rejected,before_commit=reject_guard)
                            reject_guard()
                        except BaseException as error:
                            if reject_token:self.command_latch.finish(reject_token,False)
                            self.command_error=str(error) or type(error).__name__
                            raise
                        if reject_token:self.command_latch.reject(reject_token)
                        self.sim_writes.update(rejected)
                        self.barcode=None;self.recipe=None
                        self.set_component_identity((serial,"",""),rejected=True)
                        self.scan_fields={}
                        self.scan_attempt=getattr(self,"scan_attempt",0)+1
                        self.barcode_rejection={"serial":serial,"message":str(exc),"attempt":self.scan_attempt}
                        self.command_error=str(exc)+" — "+("model -1 verified" if plc_source else "serial and model -1 verified")+"; PC ACK withheld. Scan again."
                        self.audit.add(actor,"barcode rejected",self.barcode_rejection)
                        raise model_catalog.BarcodeRejected(self.command_error) from exc
                    except (ValueError,RuntimeError) as exc:
                        self.command_error=str(exc) or type(exc).__name__
                        raise
                    if self.pending_ack==request and self.barcode!=component:
                        raise ValueError("Request already prepared with different barcode data")
                    if self.test and self.barcode!=component:
                        raise ValueError("An active master record already exists for different component data")
                plc_reset=self.plc_reset_mode()
                # Validate payloads before consuming the PLC-reset occurrence.
                # An undersized string or invalid recipe has no side effects.
                prepared_recipe=None
                if name=="barcode" and self.real and self.pending_ack!=request:
                    events={} if plc_source else {"serial":component[0]}
                    if not serial_only:events.update(part=component[1],model=component[2])
                    try:
                        events.update(model_events)
                        self.sim_plc.prepare_events(events)
                        if not plc_reset or self.plc_reset_ack_mode():
                            self.sim_plc.prepare_events({"pc_ack":expected})
                        if download_profile:
                            recipe_name=choose_recipe(self.settings.value,serial,component[1])
                            prepared_recipe=await self.selected_recipe(recipe_name,["profile"],**({"model_events":model_events} if matched_model else {}))
                            self.sim_plc.prepare(prepared_recipe,["profile"],**({"events":model_events} if matched_model else {}))
                        self.require_healthy_read()
                        self.require_barcode_occurrence(scan_occurrence)
                        if self.key()!=request[0] or self.telegram.get("pc_command")!=expected or not sequence_available(self.telegram):
                            raise ValueError("Barcode request changed before transfer")
                    except (ValueError,RuntimeError) as exc:
                        self.command_error=str(exc) or type(exc).__name__
                        raise
                token=self.command_latch.claim(expected) if plc_reset else None
                try:
                    if self.pending_ack!=request:
                        if name=="barcode":
                            events={} if plc_source else {"serial":component[0]}
                            if not serial_only:events.update(part=component[1],model=component[2])
                            events.update(model_events)
                            def before():
                                self.require_barcode_occurrence(scan_occurrence)
                                if plc_reset:self.require_plc_command_occurrence(token,expected)
                            self.recipe=None
                            try:
                                if download_profile:
                                    recipe_name=choose_recipe(self.settings.value,serial,component[1])
                                    recipe=prepared_recipe if prepared_recipe is not None else await self.selected_recipe(recipe_name,["profile"],**({"model_events":model_events} if matched_model else {}))
                                    self.transfer_receipts=await self.sim_plc.download(recipe,["profile"],events,before_commit=before)
                                    self.recipe=recipe_name
                                    self.sim_writes["recipe"]=recipe["profile"]
                                else:
                                    self.transfer_receipts=await self.sim_plc.events(events,before_commit=before)
                                    self.sim_writes.pop("recipe",None)
                            except DownloadVerificationError as exc:
                                self.transfer_receipts=exc.receipts
                                self.audit.add(actor,"barcode download verification failed",exc.receipts)
                                raise
                            if getattr(self,"cycle_generation",0)!=cycle_generation:raise ValueError("Cycle changed during barcode transfer")
                            if getattr(self,"cycle_barcode_key",None)!=request[0]:
                                self.cycle_master=None
                                self.cycle_barcode_key=request[0]
                            self.barcode=component
                            self.set_component_identity(component,matched_model)
                            self.sim_writes.update(events)
                            if matched_model:self.audit.add(actor,"barcode model/program verified",matched_model)
                            if workflow["combined_timestamp"]:
                                self.reset_dashboard_result(("combined",request[0]))
                                registered=await self.register_master(request[0],component,actor,operator=operator)
                                if getattr(self,"cycle_generation",0)!=cycle_generation or self.key()!=request[0] or not sequence_available(self.telegram) or self.telegram.get("pc_command")!=1:
                                    await self.db(self.store.end,registered["id"])
                                    raise ValueError("Barcode request changed during master-log commit")
                                self.test=registered
                                self.update_identity_master(registered)
                                await self.write_repeat_serial(registered,before_commit=before)
                                # A combined request always creates the master log. Only
                                # write a PLC timestamp/record ID if explicitly mapped.
                                timestamp_mapped=any(r["sheet"]=="PCWrite" and (r["source"] or r["name"])=="timestamp" for r in self.sim_plc.mapping["rows"])
                                if timestamp_mapped:
                                    self.transfer_receipts+=await self.sim_plc.events({"timestamp":registered["id"]},before_commit=before)
                                    self.sim_writes["timestamp"]=registered["id"]
                        elif name=="timestamp":
                            self.reset_dashboard_result(("timestamp",request[0]))
                            if not self.barcode:raise ValueError("Barcode not completed")
                            if workflow["combined_timestamp"]:
                                if not (self.test or getattr(self,"cycle_master",None)):raise ValueError("Combined barcode registration not completed")
                                # A legacy command 2 may still arrive; acknowledge the
                                # existing master record without registering another.
                                if not plc_reset:self.pending_ack=request
                            else:
                                await self.register_timestamp(actor,token=token,operator=operator)
                        else:
                            await self.save_datalog_report(request[0],s,actor,operator=operator)
                        # Preparation and DB commit are complete. ACK retries must not
                        # repeat the download, scanner transfer or report commit.
                        if not plc_reset:self.pending_ack=request
                    if not plc_reset:
                        if self.key()!=request[0] or self.telegram.get("pc_command")!=expected or not self.command_available(self.telegram,expected):
                            raise ValueError("Request changed before acknowledgement")
                        await self.ack(expected,s["request_id"],scan_occurrence)
                        self.pending_ack=None
                    elif self.plc_reset_ack_mode():
                        # The request is claimed before work. ACK only after a successful
                        # operation; a failed/ambiguous ACK never replays the operation.
                        before_ack=lambda: self.require_plc_command_occurrence(token,expected)
                        before_ack()
                        self.ack_handshake=(token,expected)
                        try:self.transfer_receipts+=await self.sim_plc.events({"pc_ack":expected},before_commit=before_ack)
                        finally:self.ack_handshake=None
                    self.audit.add(actor,name,request[0])
                    if plc_reset:self.command_latch.finish(token,True)
                    if name=="barcode":self.command_error=None;self.barcode_rejection=None
                except BaseException as exc:
                    if name=="barcode":self.command_error=str(exc) or type(exc).__name__
                    if plc_reset:self.command_latch.finish(token,False)
                    raise
            elif name=="clear_popup":
                popup = self.popup_manager.state()
                request = (a.get("id"), a.get("trigger"), a.get("value"))
                if (self.error or not popup or popup["trigger"] != "popup_id"
                        or a.get("occurrence", popup["occurrence"]) != popup["occurrence"]
                        or request != (popup["id"], popup["trigger"], popup["value"])):
                    raise ValueError("The simulator instruction changed or is unavailable")
                await self.exchange({"action": "popup", "id": 0})
                self.audit.add(actor, name, popup["id"])
            elif name=="popup_response":
                await self.respond_to_popup(a, actor)
            elif name=="download":
                self.require_configuration_download()
                groups=a.get("groups",[])
                if not isinstance(groups,list) or not groups or any(g not in ("calibration","setup","trip_limits","profile","model") for g in groups) or len(set(groups))!=len(groups):
                    raise ValueError("Select unique download groups")
                model_events={}
                if "model" in groups:
                    catalog=self.models.read()
                    if a.get("model_revision")!=model_catalog.revision(catalog):raise ValueError("Model catalog changed; refresh Download")
                    model=next((m for m in catalog["models"] if m["name"]==a.get("model")),None)
                    if model is None or model["preferred"] is None:raise ValueError("Select a model with a saved drive program")
                    if catalog.get("adapter_names") and "adapter_selection" not in model:raise ValueError("Save adapter selection for this model first")
                    selected=model_catalog.selection(catalog["models"],model["name"],model["preferred"])
                    model_events=model_catalog.plc_values(selected,self.sim_plc.mapping)
                    if getattr(self,"pending_ack",None):raise ValueError("Current PLC acknowledgement pending")
                groups=[g for g in groups if g!="model"]
                if "profile" in groups and not self.settings.value["barcode"]["profile_download"]:
                    raise ValueError("Profile download is disabled in Barcode configuration")
                recipe=await self.selected_recipe(a.get("recipe"),groups,model_events=model_events) if groups else {}
                if any(g not in recipe for g in groups):raise ValueError("Invalid download selection")
                try:self.transfer_receipts=await self.sim_plc.download(recipe,groups,model_events,guard=self.require_configuration_download)
                except DownloadVerificationError as exc:
                    self.transfer_receipts=exc.receipts
                    self.audit.add(actor,"download verification failed",exc.receipts)
                    raise
                self.sim_writes.update({g:recipe[g] for g in groups});self.audit.add(actor,name,{"groups":groups,"model_events":model_events,"verified":self.transfer_receipts})
            elif name in {"start","stop","fault","clear_fault","connect","request","popup","interlock","fault_ack","inject_ack_failure"}:
                if name=="fault_ack" and self.real:
                    reason=self.fault_reset_block_reason()
                    if reason:raise ValueError(reason)
                    # Only the mapped fault-reset request uses this transport
                    # guard. No safety feedback or PLC fault memory is modified.
                    self.require_communication_write()
                    self.transfer_receipts=await self.sim_plc.execute(
                        self.sim_plc.prepare_events({"fault_reset":True}),guard=self.require_communication_write)
                    try:
                        await self.exchange(a)
                    finally:
                        # Release the request when communication is still fresh.
                        # Never resend the rising edge on reconnect.
                        self.transfer_receipts+=await self.sim_plc.execute(
                            self.sim_plc.prepare_events({"fault_reset":False}),guard=self.require_communication_write)
                    self.audit.add(actor,"PLC fault reset request sent",self.transfer_receipts)
                    return
                if name=="fault_ack":
                    if not s.get("connected"):raise ValueError("PLC offline")
                    self.transfer_receipts=await self.sim_plc.events({"fault_reset":True})
                await self.exchange(a)
                if name=="fault_ack":
                    self.transfer_receipts+=await self.sim_plc.events({"fault_reset":False})
                if name in {"start","stop"}:
                    self.sequence_actor=actor if name=="start" else None
                    self.sequence_operator=({**operator,"account":actor} if operator else self.operator_context.copy() if self.operator_context and self.operator_context.get("account")==actor else None) if name=="start" else None
                    self.logger.submit(self.telegram,self.test)
                    if self.test:await self.db(self.finish_test_record,self.test["id"])
                    self.test=None;self.barcode=None;self.pending_ack=None;self.sequence_end_deadline=None
                if name=="fault":self.pending_ack=None
                if name=="start":
                    self.cycle_component=None;self.cycle_master=None;self.cycle_actor=None;self.cycle_operator=None
            else:raise ValueError("Unsupported simulator action")
    async def save_datalog_report(self,key,snapshot,actor,*,operator=None):
        """Commit against this cycle's verified identity, even without a timestamp."""
        report_data=self.sim_plc.report(snapshot)
        if self.real and not report_data:raise ValueError("Report tags not mapped; data log not saved")
        sources=press_reports.capture(report_data,getattr(self.sim_plc,"mapping",{}))
        tags=self.report_tag_metadata()
        payload={**snapshot,"report_data":report_data,"report_sources":sources,"report_tags":tags}
        generation=getattr(self,"cycle_generation",0)
        display_epoch=getattr(self,"dashboard_result_epoch",0)
        component=getattr(self,"cycle_component",None)
        master=getattr(self,"cycle_master",None) or self.test
        if getattr(self,"cycle_reset_pending",False):raise ValueError("Cycle changed before report commit")
        transient=master is None
        dummy=transient and not component
        if dummy:
            serial="DUMMY-"+uuid.uuid5(uuid.NAMESPACE_URL,key).hex
            master=await self.register_master(key+":dummy-master",(serial,"UNASSIGNED","UNASSIGNED"),actor,operator=operator)
            payload["master_log_type"]="dummy"
            payload["master_log_reason"]="No verified component identity at data-log request"
        elif transient:
            # One stable registration per verified barcode, not per report.
            master=await self.register_master((getattr(self,"cycle_barcode_key",None) or self.session+":cycle:"+str(generation))+":fallback",component,
                getattr(self,"cycle_actor",None) or actor,operator=getattr(self,"cycle_operator",None) or operator)
            payload["master_log_type"]="recovered_serial"
        else:
            payload["master_log_type"]="serial"
        await self.db(self.store.report,key,master["id"],payload)
        if transient:
            await self.db(self.finish_test_record,master["id"])
            if not dummy and generation==getattr(self,"cycle_generation",0):
                self.cycle_master=master
                self.update_identity_master(master)
        if getattr(self,"last_result_report",None) is None or self.last_result_report.get("request")!=key:
            self.last_result_report={"request":key,"serial":master.get("serial"),"record_id":master["id"],
                "repeat_no":master.get("repeat_no"),"type":payload["master_log_type"],
                "saved_at":datetime.now().astimezone().isoformat(),"values":self.result_monitor_values(sources),"raw":report_data,"tags":tags}
            # A timestamp received during the DB operation must not let an old
            # report repopulate a newly cleared operator display.
            if display_epoch==getattr(self,"dashboard_result_epoch",0) and generation==getattr(self,"cycle_generation",0):
                self.dashboard_result_report=self.last_result_report
        self.audit.add(actor,"data log saved",{"record_id":master["id"],"serial":master.get("serial"),"request":key,"type":payload["master_log_type"]})

    @staticmethod
    def result_monitor_values(sources):
        # Use identical side-result combination and alias rules as the report viewer.
        result=press_reports.inspection({"general":{"ended":"2000-01-01T00:00:00+00:00"},"report":[{"report_sources":sources}]})
        return {k:result[k] for k in (*press_reports.METRICS,"overall_result","lh_result","rh_result")}

    def report_tag_metadata(self):
        return [{"name":r["name"],"address":r.get("address"),"type":r.get("type"),"count":r.get("count"),"source":r.get("source") or r["name"]}
                for r in getattr(self.sim_plc,"mapping",{}).get("rows",[]) if r["sheet"]=="Report"]

    def result_monitor(self):
        master=getattr(self,"cycle_master",None) or (None if getattr(self,"cycle_reset_pending",False) else self.test)
        component=getattr(self,"cycle_component",None)
        raw={};sources={};status="Unavailable"
        if self.read_healthy():
            try:
                raw=self.sim_plc.report(self.telegram)
                sources=self.result_monitor_values(press_reports.capture(raw,getattr(self.sim_plc,"mapping",{})))
                status="Good" if raw else "Not mapped"
            except (ValueError,KeyError,IndexError,TypeError) as exc:status=str(exc)
        return {"quality":status,"raw":raw,"values":sources,"tags":self.report_tag_metadata(),"serial":master.get("serial") if master else component[0] if component else None,
                "record_id":master.get("id") if master else None,"repeat_no":master.get("repeat_no") if master else None,
                "association":"Serial master" if master else "Verified serial; master pending" if component else "No verified serial",
                "command":self.telegram.get("pc_command"),"ack":self.telegram.get("pc_ack"),
                "command_status":self.command_latch.status if self.plc_reset_mode() else None,
                "error":self.command_error,"last_saved":getattr(self,"last_result_report",None),
                "dashboard_saved":getattr(self,"dashboard_result_report",None)}

    async def write_repeat_serial(self, registered, before_commit=None):
        """Write the drive serial using the committed master-log repeat before ACK."""
        if not any(r["sheet"]=="PCWrite" and (r["source"] or r["name"])=="serial_swapped" for r in self.sim_plc.mapping["rows"]):
            return
        serial=registered["serial"]
        repeat=registered["repeat_no"]
        if type(repeat) is not int or repeat<0:
            raise ValueError("Invalid master-log repeat number")
        events={"serial_swapped":f"{serial}_{repeat}"}
        self.sim_plc.prepare_events(events)
        self.transfer_receipts+=await self.sim_plc.events(events,before_commit=before_commit)
        self.sim_writes.update(events)

    async def register_master(self,key,component,actor,*,operator=None):
        selected=self.sequence_operator or ({**operator,"account":actor} if operator else self.operator_context if self.operator_context and self.operator_context.get("account")==actor else None)
        name=selected["name"] if selected else self.sequence_actor or actor
        identity=getattr(self,"component_identity",{})
        variant=identity.get("variant") if identity.get("serial")==component[0] and identity.get("model")==component[2] else None
        args=(key,*component,name,self.shifts.current())
        registered=await self.db(self.store.register,*args,*([variant] if variant else []))
        self.audit.add(actor,"Master log registered",{"record_id":registered["id"],"serial":component[0]})
        self.audit.add(actor,"production operator registered",{"record_id":registered["id"],"operator_name":name,"operator_id":selected.get("id") if selected else None,"production_account":selected.get("account") if selected else self.sequence_actor or actor})
        return registered
    async def register_timestamp(self,actor,*,token=None,operator=None):
        key=self.key()
        generation=getattr(self,"cycle_generation",0)
        existing=getattr(self,"cycle_master",None)
        registered=existing or await self.register_master(key,self.barcode,actor,operator=operator)
        if generation!=getattr(self,"cycle_generation",0) or self.key()!=key or not self.telegram.get("connected") or self.telegram.get("pc_command")!=2 or not self.telegram.get("sequence_on") or self.telegram.get("bench_status") in (2,3):
            if not existing:await self.db(self.store.end,registered["id"])
            raise ValueError("Request changed during database commit")
        if not existing or self.test:self.test=registered
        self.update_identity_master(registered)
        if token is None:
            self.transfer_receipts=await self.sim_plc.events({"timestamp":registered["id"]})
        else:
            self.transfer_receipts=await self.sim_plc.events({"timestamp":registered["id"]},before_commit=lambda: self.require_plc_command_occurrence(token,2))
        await self.write_repeat_serial(registered,before_commit=(lambda: self.require_plc_command_occurrence(token,2)) if token is not None else None)
        self.sim_writes["timestamp"]=registered["id"]
    async def respond_to_popup(self, action, actor):
        manager = self.popup_manager

        def active_button():
            if self.error or self.transport.broken:
                raise ValueError("Simulator feedback is unavailable")
            return manager.button(action.get("id"), action.get("occurrence"), action.get("button"))

        button = active_button()
        if button is None:
            return
        binding = validate_button_binding(button, self.settings.value["tags"], self.sim_plc.mapping["rows"])
        write = button["write_enabled"]
        response = {"button": button["label"], "actor": actor, "write_enabled": write,
                    "simulated": True, "address": button.get("address"), "value": button.get("value"),
                    "type": button.get("type")}
        if write:
            self.require_healthy_read()
            if self.virtual and button["address"].startswith("SIM."):
                raise ValueError("Map popup response to a PCWrite SLMP tag in virtual PLC mode")
            if not button["address"].startswith("SIM."):
                source = binding["source"] or binding["name"]
                operations = self.sim_plc.prepare_events({source: button["value"]})
                if not operations:
                    raise ValueError("Popup destination is absent from the active simulator mapping")
                self.transfer_receipts = await self.sim_plc.execute(operations, before_commit=active_button)
            self.sim_writes[response["address"]] = response["value"]
        manager.response = response
        self.audit.add(actor, "popup_response", {**response, "id": action["id"],
                       "occurrence": manager.occurrence, "serial": self.barcode[0] if self.barcode else ""})

    async def verify_consumed_ack(self,transfer,received):
        """Confirm a fast PLC-owned ACK reset, not just a raw mismatch."""
        context=getattr(self,"ack_handshake",None)
        if not self.real or not self.plc_reset_ack_mode() or context is None:return False
        token,expected=context
        # A successful write response precedes this callback. The configured
        # ACK may be REAL32 (-1.0/0.0) or UINT16 (65535/0).
        reset=tuple(received) in ((0,0),(0,0xBF80),(0,),(0xFFFF,))
        if not reset:return False
        fresh=await self.exchange({"action":"poll","dt_ms":self.profile["poll_ms"]})
        if not self.control_ready() or not self.writes_enabled() or not self.fault_feedback_good():return False
        next_command=fresh.get("pc_command")
        if next_command==0:return True
        # A PLC can consume ACK and reach the next logging command within a
        # single PC poll. Only allow forward barcode/timestamp -> data-log
        # progression, or barcode -> timestamp, with this just-written ACK.
        if (expected,next_command) not in ((1,2),(1,6),(2,6)):return False
        if not self.command_available(fresh,next_command):return False
        if next_command!=6 and any(x!=-1 for x in fresh.get("faults",[])):return False
        if not self.command_latch.pending(next_command):
            if self.command_latch.status!="waiting_zero":return False
            self.command_latch.observe(True,0)
            self.command_latch.observe(True,next_command)
        return True

    async def ack(self,command,request_id,scan_occurrence=None):
        """Retry only ACK, never the committed database operation."""
        if self.plc_reset_mode():raise ValueError("PLC-reset mode uses the command occurrence ACK path, not request-ID ACK")
        # The isolated event is staged once per ACK invocation; Rust owns consumption.
        before_commit = (lambda: self.require_barcode_occurrence(scan_occurrence)) if scan_occurrence else None
        if command==6:
            def before_commit():
                self.require_healthy_read()
                if not self.datalog_available(self.telegram) or self.telegram.get("request_id")!=request_id or (self.real and not self.fault_feedback_good()):raise ValueError("Obsolete datalog acknowledgement")
        if self.virtual and not self.sim_plc.prepare_events({"pc_ack":command}):raise ValueError("PC acknowledgement is not mapped")
        self.transfer_receipts+=await self.sim_plc.events({"pc_ack":command}, before_commit=before_commit)
        self.audit.add("system","PC ACK write returned",{"command":command,"request_id":request_id})
        if self.virtual:
            for _ in range(5 if self.real else 1):
                s=await self.exchange({"action":"ack","command":command,"request_id":request_id})
                if s["request_id"]==request_id and s["pc_ack"]==command and s["pc_command"]==0:return
                if s["request_id"]!=request_id or not s["connected"] or (command!=6 and not s["sequence_on"]):break
                await asyncio.sleep(.05)
            if self.real:self.invalidate_read()
            raise RuntimeError("PLC did not confirm acknowledgement; inspect before retrying")
        for attempt in range(5):
            self.require_healthy_read()
            if not self.telegram.get("connected") or self.telegram.get("request_id")!=request_id:raise ValueError("Obsolete acknowledgement")
            if command!=6 and (not self.telegram.get("sequence_on") or self.telegram.get("bench_status") in (2,3)):raise ValueError("Obsolete acknowledgement")
            if command==6 and self.telegram.get("pc_command")!=0 and not self.datalog_available(self.telegram):raise ValueError("Obsolete datalog acknowledgement")
            if self.telegram.get("pc_command")==0 and self.telegram.get("pc_ack")==command:return
            if scan_occurrence:self.require_barcode_occurrence(scan_occurrence)
            try:
                s=await self.exchange({"action":"ack","command":command,"request_id":request_id})
                if s["pc_ack"]==command and s["pc_command"]==0:return
            except ValueError:
                self.ack_retries+=1
                if attempt==4:raise
                await asyncio.sleep(.1)
        raise RuntimeError("Acknowledgement verification failed")
    def fault_feedback_good(self):
        if self.real:
            return self.group_quality()["Fault"]["quality"]=="good" and self.telegram.get("faults_available") is True
        return self.read_healthy() and self.telegram.get("faults_available",True)

    def fault_reset_block_reason(self):
        if not self.read_healthy():return "PLC communication unavailable"
        if not self.writes_enabled():return "PLC write access unavailable"
        if self.real:
            # This is a request to the PLC, not an override of its safety state.
            # The PLC decides whether to accept the operator's reset request.
            fields=[r for r in self.sim_plc.mapping["rows"] if r["sheet"]=="PCWrite" and (r["source"] or r["name"])=="fault_reset"]
            if len(fields)!=1 or (fields[0]["type"],fields[0]["count"])!=("boolean",1) or not fields[0]["address"].startswith("M"):return "Configured scalar M Boolean fault_reset mapping required"
        else:
            if not self.fault_feedback_good():return "Fault feedback unavailable"
            if not any(x!=-1 for x in self.telegram.get("faults",[])):return "No active faults"
        return ""

    async def acknowledge_faults_locally(self,ids,actor):
        async with self.lock:
            if not self.fault_feedback_good():raise ValueError("Fresh fault feedback required")
            active=set(self.telegram.get("faults",[]))-{-1}
            if not isinstance(ids,list) or any(type(i) is not int for i in ids) or not ids or set(ids)!=active:
                raise ValueError("Active faults changed; review the current fault list")
            new=active-self.acknowledged_faults
            if new:self.audit.add(actor,"local fault acknowledgement (no PLC write)",sorted(new))
            self.acknowledged_faults.update(active)
            return sorted(self.acknowledged_faults)

    def state(self):
        client=getattr(self.transport,"client",None)
        tcp_connected=client.connected if self.virtual and client is not None else False
        quality=self.group_quality()
        fault_good=quality is None or quality["Fault"]["quality"]=="good"
        telegram={**self.telegram,"io":self.io_diagnostics.read(self.sim_plc,self.telegram,self.read_healthy(),quality)}
        if not fault_good:telegram.update(faults_available=False,faults=[])
        return {"production_timing":self.production_timing.snapshot() if hasattr(self,"production_timing") else {},"map_revision":getattr(self,"map_revision",0),"result_monitor":self.result_monitor(),"command_protocol":("plc_reset_ack" if self.plc_reset_ack_mode() else "plc_reset_no_ack") if self.plc_reset_mode() else "request_id_ack","command_latch_status":self.command_latch.status if self.plc_reset_mode() else None,"acknowledged_faults":sorted(self.acknowledged_faults),"fault_reset_block_reason":self.fault_reset_block_reason(),"configuration_download_block_reason":self.configuration_download_block_reason(),"barcode_workflow":{k:self.settings.value["barcode"].get(k,plc_barcode.DEFAULTS.get(k)) for k in ("scanner_enabled","default_serial","scan_order","profile_download","combined_timestamp","scanner_source","plc_barcode_address","plc_barcode_bytes","plc_barcode_byte_order")},"group_quality":quality,"plc_online":self.plc_online(),"tcp_connected":tcp_connected,"data_available":bool(self.telegram.get("data_available",self.last_good_read is not None)),"current_shift":self.shifts.current(),"slmp_data_valid":self.read_healthy(),"control_ready":self.control_ready(),"read_healthy":self.read_healthy(),"pc_heartbeat":{"value":self.pc_heartbeat,"status":self.heartbeat_status if self.read_healthy() else "blocked","interval_ms":self.profile["poll_ms"]},"mode":"REAL SLMP" if self.real else "VIRTUAL SLMP" if self.virtual else "SIMULATION ONLY","writes_enabled":self.writes_enabled(),"ipc":self.transport.mode,"database_backend":self.backend,"profile_id":self.profile["id"],"telegram":telegram,"active_fault_details":self.fault_catalog.active(telegram.get("faults",[])),"test":self.test,"component_identity":dict(getattr(self,"component_identity",{})),"probes":self.probes.snapshot(),"error":self.error,"logger":self.logger.status(),"popup":operator_popup(self.popup_manager.state()),"barcode_occurrence":self.barcode_occurrence,"scan_attempt":getattr(self,"scan_attempt",0),"barcode_rejection":getattr(self,"barcode_rejection",None),"recipe":self.recipe,"sim_writes":self.sim_writes,"transfer_receipts":self.transfer_receipts,"write_verification_history":getattr(self.sim_plc,"write_history",[]),"barcode_scanner":self.scanner.snapshot(),"plc_barcode_status":getattr(self,"plc_barcode_status",{}),"scanned":dict(self.scan_fields),"resources":self.resource_data,"poll_target_ms":self.profile["poll_ms"],"poll_interval_ms":self.poll_interval,"poll_overruns":self.poll_overruns,"database_error":self.db_error,"auto_commands":self.auto_commands,"scan_auto_ready":bool(self.auto_commands and self.sequence_actor and self.writes_enabled()),"command_error":self.command_error,"command_retries":self.command_retries,"ack_retries":self.ack_retries,"simulator_restarts":self.restarts}
    async def close(self):
        """Release every started resource, including after partial startup failure."""
        errors=[]
        async def attempt(fn,*args):
            try:await fn(*args)
            except Exception as exc:errors.append(exc)
        try:
            tasks=[getattr(self,name,None) for name in ("command_task","resource_task","task")]
            tasks=[task for task in tasks if task is not None]
            for task in tasks:task.cancel()
            if tasks:await asyncio.gather(*tasks,return_exceptions=True)
            if getattr(self,"fault_tasks",None):await asyncio.gather(*self.fault_tasks,return_exceptions=True)
            if getattr(self,"scanner",None):await attempt(asyncio.to_thread,self.scanner.close)
            if getattr(self,"automatic_outputs",None):await attempt(asyncio.to_thread,self.automatic_outputs.close)
            if getattr(self,"logger",None):await attempt(asyncio.to_thread,self.logger.close)
            if getattr(self,"virtual",False) or getattr(self.transport.adapter,"process",None):await attempt(self.transport.close)
            if getattr(self,"store",None):await attempt(self.db,self.store.close)
        finally:
            self.dbpool.shutdown()
            if getattr(self,"project_lock",None):self.project_lock.close()
        if errors:raise RuntimeError("One or more engines failed to close") from errors[0]
@asynccontextmanager
async def lifespan(app):
    await asyncio.to_thread(require_demo_license,ROOT)
    app.state.runtime=Runtime()
    try:
        await app.state.runtime.start()
        yield
    finally:
        await app.state.runtime.close()
app=FastAPI(lifespan=lifespan)
app.add_middleware(TrustedHostMiddleware,allowed_hosts=["127.0.0.1","localhost","testserver"])
@app.middleware("http")
async def secure_headers(request,call_next):
    origin=request.headers.get("origin")
    if request.method not in ("GET","HEAD","OPTIONS") and origin and origin!=str(request.base_url).rstrip("/"):
        return JSONResponse({"detail":"Invalid origin"},status_code=403)
    response=await call_next(request)
    response.headers["X-Content-Type-Options"]="nosniff"
    response.headers["X-Frame-Options"]="DENY"
    response.headers["Referrer-Policy"]="no-referrer"
    if request.url.path.startswith("/api/"):response.headers["Cache-Control"]="no-store"
    return response
app.mount("/assets",StaticFiles(directory=ROOT/"frontend"),name="assets")
@app.get("/api/profile")
async def profile():
    r=app.state.runtime
    return {**r.profile,"bootstrap_password_location":str(r.layout.password_file)}
@app.get("/desktop/automatic-output-browse")
def output_browse_browser():
    return Response(status_code=204)

@app.get("/desktop/exit")
def browser_exit():
    return RedirectResponse("/",status_code=303)

def dashboard_identity(request,*,selected=True):
    r=request.app.state.runtime
    token=request.cookies.get("dashboard_session")
    user=r.accounts.identify(token)
    if not user:return None
    operator=r.operator_sessions.get(token)
    if selected and user["role"]!="Admin" and not operator:return None
    return {**user,"operator":operator,"operator_required":user["role"]!="Admin" and operator is None}

@app.get("/operator-selection")
def operator_selection_page(request:Request):
    user=dashboard_identity(request,selected=False)
    if not user or "view" not in user["permissions"]:return RedirectResponse("/login",303)
    if not user["operator_required"]:return RedirectResponse("/",303)
    return FileResponse(ROOT/"frontend/login.html",headers={"Cache-Control":"no-store"})

@app.get("/login")
def login_page(request:Request):
    user=dashboard_identity(request,selected=False)
    if user and "view" in user["permissions"]:return RedirectResponse("/operator-selection" if user["operator_required"] else "/",status_code=303)
    return FileResponse(ROOT/"frontend/login.html",headers={"Cache-Control":"no-store"})

@app.get("/")
def index(request:Request):
    user=dashboard_identity(request,selected=False)
    if not user or "view" not in user["permissions"]:return RedirectResponse("/login",status_code=303)
    if user["operator_required"]:return RedirectResponse("/operator-selection",303)
    return FileResponse(ROOT/"frontend/index.html",headers={"Cache-Control":"no-store"})

from .security.auth import TOOL_PERMISSIONS
@app.get("/tools/database")
def database_window(request:Request):
    user=app.state.runtime.accounts.identify(request.cookies.get("dashboard_session"))
    if not user or user["role"]!="Admin" or "configure" not in user["permissions"]:raise HTTPException(403,"Administrator required")
    return FileResponse(ROOT/"frontend/tools/database.html",headers={"Cache-Control":"no-store"})

@app.get("/desktop/deployment-manager")
def deployment_manager_browser(request:Request):
    user=dashboard_identity(request)
    if not user or "backup" not in user["permissions"] or "backup" not in user["tools"]:raise HTTPException(403,"Backup permission required")
    return RedirectResponse("/tools/backup",status_code=303)

@app.get("/tools/{tool}")
def tool_window(tool:str,request:Request):
    permission=TOOL_PERMISSIONS.get(tool)
    if not permission:raise HTTPException(404,"Unknown tool")
    user=dashboard_identity(request)
    if not user:raise HTTPException(401,"Login and operator selection required")
    if permission not in user["permissions"] or tool not in user["tools"] or tool=="sim" and (app.state.runtime.virtual or "configure" not in user["permissions"]):raise HTTPException(403,"Access denied")
    return FileResponse(ROOT/"frontend/tools"/(tool+".html"),headers={"Cache-Control":"no-store"})

def require(permission):
    def check(request: Request):
        runtime=request.app.state.runtime
        user=dashboard_identity(request)
        if not user:raise HTTPException(401,"Login and operator selection required")
        if permission not in user["permissions"]:raise HTTPException(403,"Access denied")
        # Browser-origin writes must originate from the local application.
        origin=request.headers.get("origin")
        if request.method not in ("GET","HEAD") and origin and origin!=str(request.base_url).rstrip("/"):
            raise HTTPException(403,"Invalid origin")
        return user
    return check

@app.post("/api/login")
async def login(a:dict,response:Response,request:Request):
    r=app.state.runtime
    token=await asyncio.to_thread(r.accounts.login,a.get("name"),a.get("password"))
    if not token:raise HTTPException(401,"Invalid credentials or retry limit")
    response.set_cookie("dashboard_session",token,httponly=True,samesite="strict",max_age=28800)
    user=r.accounts.identify(token);r.audit.add(user["name"],"login")
    old=request.cookies.get("dashboard_session")
    if old:
        r.native_delegation.logout(old);r.operator_sessions.discard(old);r.accounts.logout(old)
    r.operator_sessions.prune(r.accounts)
    # A pending non-admin login is not eligible for native SSO or PLC actions.
    r.native_delegation.login(token if user["role"]=="Admin" else None)
    r.operator_actor=None;r.operator_context=None;r.operator_token=None
    if user["role"]=="Admin" and "view" in user["permissions"]:
        r.operator_actor=user["name"];r.operator_token=token
    return {**user,"operator_required":user["role"]!="Admin"}

@app.get("/api/operator-selection")
def available_operators(request:Request):
    user=dashboard_identity(request,selected=False)
    if not user or "view" not in user["permissions"]:raise HTTPException(401,"Login required")
    return {"required":user["operator_required"],"operators":request.app.state.runtime.operators.list(),"account":user["name"]}

@app.post("/api/operator-selection")
async def select_operator(a:dict,request:Request):
    r=request.app.state.runtime
    user=dashboard_identity(request,selected=False)
    if not user or "view" not in user["permissions"]:raise HTTPException(401,"Login required")
    if not user["operator_required"]:raise HTTPException(409,"Operator selection already completed or not required")
    if set(a)!={"id"}:raise HTTPException(400,"Select a configured operator ID")
    async with r.lock:
        operator=r.operators.get(a["id"])
        if not operator:raise HTTPException(400,"Operator ID is not configured")
        token=request.cookies.get("dashboard_session")
        if not r.accounts.identify(token):raise HTTPException(401,"Login required")
        if not r.operator_sessions.select(token,operator):raise HTTPException(409,"Operator already selected")
        r.audit.add(user["name"],"production operator selected",operator)
        r.native_delegation.login(token)
        # Normal production handshakes are not simulator privileges.
        r.operator_actor=user["name"];r.operator_token=token;r.operator_context={**operator,"account":user["name"]}
        return {"operator":operator}

@app.get("/api/me")
async def me(user=Depends(require("view"))):return user

@app.post("/api/logout")
async def logout(request:Request,response:Response):
    token=request.cookies.get("dashboard_session")
    r=request.app.state.runtime
    r.native_delegation.logout(token);r.operator_sessions.discard(token);r.accounts.logout(token)
    if token and token==r.operator_token:
        r.operator_actor=None;r.operator_context=None;r.operator_token=None
    response.delete_cookie("dashboard_session")
    return {"ok":True}

@app.get("/api/state")
async def state(user=Depends(require("view"))):return app.state.runtime.state()

@app.get("/api/diagnostics/barcode-model")
async def barcode_model_diagnostic(serial:str,user=Depends(require("view"))):
    """Read-only model lookup and payload preview. No scanner queue or PLC I/O."""
    r=app.state.runtime
    try:
        return model_catalog.diagnostic_preview(r.models.read(),serial,r.settings.value["barcode"],
            r.sim_plc.mapping,r.sim_plc.prepare_events,
            ack_required=not r.plc_reset_mode() or r.plc_reset_ack_mode())
    except (ValueError,RuntimeError,OSError,KeyError) as exc:
        raise HTTPException(409,str(exc)) from exc

@app.get("/api/diagnostics/configuration-profiles")
async def diagnostic_configuration_profiles(user=Depends(require("configure"))):
    return {"profiles":sorted(app.state.runtime.settings.value["recipes"])}

@app.post("/api/diagnostics/configuration-readback")
async def diagnostic_configuration_readback(a:dict,user=Depends(require("configure"))):
    from .plc.configuration_readback import compare,GROUPS
    from .plc.plc_transactions import split_address
    from copy import deepcopy
    from datetime import datetime,timezone
    r=app.state.runtime
    groups=a.get("groups")
    name=a.get("profile")
    if set(a)!={"profile","groups"} or not isinstance(name,str) or not isinstance(groups,list) or not groups or any(not isinstance(g,str) or g not in GROUPS for g in groups) or len(set(groups))!=len(groups):
        raise HTTPException(400,"Select a profile and unique configuration groups")
    try:
        plc=r.sim_plc
        profiles=r.settings.value["recipes"]
        if name not in profiles:raise ValueError("Unknown profile")
        paths=load_sources(r.layout.folder("downloads")/"download-sources.json",profiles).get(name,{})
        recipe=await asyncio.to_thread(retrieve,deepcopy(profiles[name]),dict(paths),groups,plc.mapping)
        async def read_block(addr,count):
            # Serialize each direct read with the runtime's operational commands.
            # Release between blocks so acquisition and heartbeat can continue.
            async with r.lock:
                if plc is not r.sim_plc:raise ValueError("Active PLC map changed; retry")
                if not r.read_healthy():raise ValueError("PLC read communication unhealthy")
                if r.telegram.get("sequence_on") is not False:raise ValueError("Configuration readback requires confirmed sequence OFF")
                if plc.wire is not None:
                    return await plc.wire.read_block(addr,count)
                device,start=split_address(addr)
                try:return tuple(plc.memory[device,start+i] for i in range(count))
                except KeyError as exc:raise ValueError("Simulation register not initialized: "+addr) from exc
        started=datetime.now(timezone.utc).isoformat()
        result=await compare(plc,recipe,groups,read_block)
        completed=datetime.now(timezone.utc).isoformat()
        return {**result,"profile":name,"mode":"REAL SLMP" if r.real else "VIRTUAL SLMP" if r.virtual else "SIMULATION ONLY",
            "sources":{g:paths.get("setup_trip") if g in ("setup","trip_limits") and paths.get("setup_trip") else paths.get(g) or "Internal profile values" for g in groups},
            "started":started,"completed":completed}
    except (ValueError,RuntimeError,OSError,KeyError,TypeError) as exc:
        raise HTTPException(409,str(exc) or "Configuration readback failed") from exc

@app.get("/api/diagnostics/telegram-map")
async def telegram_diagnostic_map(user=Depends(require("view"))):
    """Describe the running acquisition map, not an unsaved editor draft."""
    from .plc.plc_blocks import WIDTHS, address
    r=app.state.runtime
    result={}
    for group,block,sim_base,sim_count in (
        ("Telegram",r.sim_plc.plan.telegram,1600,200),
        ("Fault",r.sim_plc.plan.fault,1500,50)):
        if block is None:
            result[group]=None
            continue
        start=address(block.start) if r.real else sim_base
        count=block.count if r.real else sim_count
        sources={row["name"]:row["source"] or row["name"] for row in r.sim_plc.mapping["rows"] if row["sheet"]==group}
        result[group]={"start":start,"count":count,"fields":[
            {"name":field.name,"source":sources.get(field.name,field.name),
             "offset":address(block.start)-start+field.offset,"type":field.kind,
             "count":field.count,"width":WIDTHS[field.kind],"word_order":field.word_order}
            for field in block.fields]}
    return result

def raw_tcp_client():
    r=app.state.runtime
    client=getattr(r.transport,"client",None)
    if not r.virtual or client is None:raise HTTPException(409,"Raw TCP monitor requires Real or Virtual SLMP mode")
    return client

@app.get("/api/diagnostics/tcp")
async def raw_tcp_snapshot(after:int=0,user=Depends(require("configure"))):
    if after<0:raise HTTPException(400,"Invalid capture cursor")
    client=raw_tcp_client()
    return {**client.monitor.snapshot(after),"connected":client.connected,"endpoint":f"{client.host}:{client.port}"}

@app.put("/api/diagnostics/tcp")
async def raw_tcp_control(a:dict,user=Depends(require("configure"))):
    client=raw_tcp_client()
    if a=={"action":"start"}:client.monitor.start()
    elif a=={"action":"stop"}:client.monitor.stop()
    elif a=={"action":"clear"}:client.monitor.clear()
    else:raise HTTPException(400,"Unsupported monitor action")
    app.state.runtime.audit.add(user["name"],"raw TCP monitor",a["action"])
    return {"ok":True}

# These are bounded production requests, still validated by Runtime.action
# and the existing PLC communication, mapping and active-request checks.
PRODUCTION_ACTIONS=frozenset({"barcode","timestamp","datalog","popup_response","fault_ack"})

@app.post("/api/sim")
async def action(a:dict,user=Depends(require("view"))):
    name=a.get("action")
    if not isinstance(name,str):raise HTTPException(400,"Invalid action")
    if name not in PRODUCTION_ACTIONS:
        if "simulate" not in user["permissions"]:raise HTTPException(403,"Engineering access required")
        if name in {"download","start","stop","fault","clear_fault","connect","request","popup","interlock","inject_ack_failure"} and "configure" not in user["permissions"]:raise HTTPException(403,"Engineering access required")
    try:await app.state.runtime.action(a,user["name"],operator=user.get("operator"));return app.state.runtime.state()
    except DownloadVerificationError as e:
        raise HTTPException(409,{"message":str(e),"transfer_receipts":e.receipts}) from e
    except (ValueError,RuntimeError) as e:raise HTTPException(409,str(e))
    except Exception:raise HTTPException(503,"Engine operation failed; see diagnostics")

@app.post("/api/faults/acknowledge")
async def acknowledge_faults(a:dict,user=Depends(require("view"))):
    if set(a)!={"ids"}:raise HTTPException(400,"Expected active fault IDs")
    try:ids=await app.state.runtime.acknowledge_faults_locally(a["ids"],user["name"])
    except ValueError as e:raise HTTPException(409,str(e))
    return {"acknowledged_faults":ids,"plc_write":False}

@app.get("/api/fault-history")
async def fault_history(from_date:str="",to_date:str="",offset:int=0,limit:int=100,user=Depends(require("view"))):
    if not 0<=offset<=1000000 or not 1<=limit<=200:
        raise HTTPException(400,"Invalid history page")
    try:start,end=date_bounds(from_date,to_date)
    except ValueError as e:raise HTTPException(400,str(e)) from e
    r=app.state.runtime
    rows=await r.db(r.store.fault_history,start,end,limit+1,offset)
    return {"rows":[history_row(row,r.fault_catalog.value) for row in rows[:limit]],
            "has_more":len(rows)>limit,"offset":offset}

@app.get("/api/fault-analysis")
async def fault_analysis(from_date:str="",to_date:str="",user=Depends(require("view"))):
    try:start,end=date_bounds(from_date,to_date)
    except ValueError as e:raise HTTPException(400,str(e)) from e
    r=app.state.runtime
    rows=await r.db(r.store.fault_history,start,end,10001,0)
    if len(rows)>10000:raise HTTPException(400,"More than 10000 occurrences; narrow the date range")
    return summarize_faults(history_row(row,r.fault_catalog.value) for row in rows)

@app.get("/api/fault-catalog")
async def fault_catalog(user=Depends(require("configure"))):
    return {"count":len(app.state.runtime.fault_catalog.value)}

@app.put("/api/fault-catalog")
async def save_fault_catalog(request:Request,kind:str="csv",user=Depends(require("configure"))):
    data=bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data)>4*1024*1024:raise HTTPException(413,"Fault catalog too large")
    try:value=await asyncio.to_thread(import_catalog,bytes(data),kind)
    except Exception as exc:raise HTTPException(400,str(exc) if isinstance(exc,ValueError) else "Invalid fault catalog")
    r=app.state.runtime
    async with r.lock:
        if r.telegram.get("sequence_on") or r.logger.status()["state"]=="recording":
            raise HTTPException(409,"Finish active logging first")
        r.fault_catalog.save(value);r.audit.add(user["name"],"fault catalog imported",len(value))
    return {"count":len(value)}

@app.get("/api/io")
async def read_io(user=Depends(require("view"))):
    r=app.state.runtime
    good=r.read_healthy()
    quality=r.group_quality()
    connected=r.transport.client.connected if r.real else good
    return {"connected":connected,"mode":"REAL SLMP" if r.real else "VIRTUAL SLMP" if r.virtual else "SIMULATION ONLY","group_quality":quality,"groups":r.io_diagnostics.read(r.sim_plc,r.telegram,good,quality)}

@app.get("/api/adapter-display")
async def adapter_display(user=Depends(require("view"))):
    """Display the barcode-selected production adapters, not the configuration editor selection."""
    runtime=app.state.runtime
    value=runtime.models.read()
    identity=getattr(runtime,"component_identity",{})
    selected=identity if identity.get("serial") else {}
    return {"names":value.get("adapter_names",[]),"model":selected.get("family",selected.get("model")),"variant":selected.get("variant"),
            "selection":selected.get("adapter_selection"),"order":app.state.runtime.models.display_order(value)}

@app.get("/api/io/config")
async def get_io_config(user=Depends(require("configure"))):
    r=app.state.runtime
    if r.real:raise HTTPException(409,"Configure real I/O in the PLC tag configuration")
    return r.io_diagnostics.mapping(r.sim_plc)

@app.put("/api/io/config")
async def save_io_config(a:dict,user=Depends(require("configure"))):
    r=app.state.runtime
    async with r.lock:
        try:result=r.io_diagnostics.save(a["rows"])
        except (ValueError,KeyError,TypeError) as e:raise HTTPException(400,str(e))
        r.audit.add(user["name"],"I/O diagnostics mapping saved",len(result))
        return result

@app.get("/api/display-parameters")
async def display_parameters(user=Depends(require("view"))):
    return app.state.runtime.display_config.catalog

@app.get("/api/display/{kind}")
async def get_display(kind:str,user=Depends(require("view"))):
    r=app.state.runtime
    if kind not in r.display_config.values:raise HTTPException(404,"Unknown display")
    return r.display_config.values[kind]

@app.put("/api/display/{kind}")
async def put_display(kind:str,a:dict,user=Depends(require("configure"))):
    r=app.state.runtime
    async with r.lock:
        try:result=r.display_config.save(kind,a)
        except (ValueError,KeyError,TypeError) as e:raise HTTPException(400,str(e))
        r.audit.add(user["name"],"display configuration saved",kind)
        return result

def require_database_admin(user=Depends(require("configure"))):
    if user["role"]!="Admin":raise HTTPException(403,"Administrator required")
    return user

@app.get("/api/database/config")
async def database_config(user=Depends(require_database_admin)):
    r=app.state.runtime
    return {"active":database_connection.describe(r.db_config),"pending":database_connection.load(r.layout.folder("settings"),pending=True)}

@app.post("/api/database/test")
async def database_test(a:dict,user=Depends(require_database_admin)):
    try:
        candidate=database_connection.validate(a)
        if demo_mode(ROOT) and candidate["backend"]!="sqlite":raise HTTPException(403,"Demo edition requires local SQLite")
        await asyncio.to_thread(database_connection.probe,candidate,sqlite_path=app.state.runtime.layout.folder("database")/"sim.sqlite")
        if candidate["backend"]!="sqlite":
            await asyncio.to_thread(database_connection.probe,candidate,read_only=True)
    except (ValueError,RuntimeError) as exc:raise HTTPException(400,str(exc))
    return {"ok":True}

@app.put("/api/database/config")
async def database_save(a:dict,user=Depends(require_database_admin)):
    r=app.state.runtime
    # Network probes must not hold the PLC runtime lock.
    try:
        candidate=database_connection.validate(a)
        if demo_mode(ROOT) and candidate["backend"]!="sqlite":raise HTTPException(403,"Demo edition requires local SQLite")
        await asyncio.to_thread(database_connection.probe,candidate,sqlite_path=r.layout.folder("database")/"sim.sqlite")
        if candidate["backend"]!="sqlite":
            await asyncio.to_thread(database_connection.probe,candidate,read_only=True)
    except (ValueError,RuntimeError,OSError) as exc:raise HTTPException(400,str(exc))
    async with r.lock:
        if (not r.read_healthy() or r.telegram.get("sequence_on") is not False
                or r.telegram.get("bench_status")!=0 or r.test or r.pending_ack
                or r.logger.status()["state"]=="recording" or r.telegram.get("pc_command")!=0):
            raise HTTPException(409,"Healthy idle PLC, no pending command and no logging required")
        try:database_connection.stage(r.layout.folder("settings"),candidate)
        except OSError:raise HTTPException(503,"Cannot save database configuration") from None
        r.audit.add(user["name"],"database configuration staged for restart",candidate)
        return {"pending":candidate}

def require_shift_access(user=Depends(require("configure"))):
    if "shifts" not in user["tools"]:raise HTTPException(403,"Shift configuration access denied")
    return user

@app.get("/api/operators")
async def operator_config(user=Depends(require_shift_access)):
    return {"operators":app.state.runtime.operators.list()}

@app.put("/api/operators")
async def save_operator_config(a:dict,user=Depends(require_shift_access)):
    r=app.state.runtime
    async with r.lock:
        if r.test or r.pending_ack or r.telegram.get("sequence_on") or r.logger.status()["state"]=="recording":
            raise HTTPException(409,"Finish the active test and logging first")
        try:
            if set(a)!={"operators"}:raise ValueError("Expected operator entries")
            rows=r.operators.save(a["operators"])
        except (ValueError,TypeError) as exc:raise HTTPException(400,str(exc)) from exc
        except OSError:raise HTTPException(503,"Unable to save operator configuration") from None
        r.audit.add(user["name"],"operator roster changed",rows)
        return {"operators":rows}

@app.get("/api/shifts")
async def shift_config(user=Depends(require_shift_access)):
    s=app.state.runtime.shifts
    return {"shifts":s.rows,"current":s.current(),"timezone":"Asia/Kolkata"}

@app.put("/api/shifts")
async def save_shift_config(a:dict,user=Depends(require_shift_access)):
    r=app.state.runtime
    async with r.lock:
        if r.test or r.pending_ack or r.telegram.get("sequence_on") or r.logger.status()["state"]=="recording":
            raise HTTPException(409,"Finish the active test and logging first")
        if r.real and (not r.read_healthy() or r.telegram.get("sequence_on") is not False or r.telegram.get("bench_status")!=0):
            raise HTTPException(409,"Confirm healthy idle PLC before changing shifts")
        try:
            if set(a)!={"shifts"}:raise ValueError("Expected shift entries")
            rows=r.shifts.save(a["shifts"])
        except (ValueError,TypeError) as exc:raise HTTPException(400,str(exc))
        except OSError:raise HTTPException(503,"Unable to save shift configuration") from None
        r.audit.add(user["name"],"shift schedule changed",rows)
        return {"shifts":rows,"current":r.shifts.current(),"timezone":"Asia/Kolkata"}

from .configuration import features

@app.get("/api/automatic-outputs")
async def read_automatic_outputs(user=Depends(require("configure"))):
    r=app.state.runtime
    return {"config":automatic_outputs.read_config(r.layout.folder("settings")),"status":r.automatic_outputs.status()}

@app.put("/api/automatic-outputs")
async def save_automatic_outputs(a:dict,user=Depends(require("configure"))):
    r=app.state.runtime
    async with r.lock:
        if r.telegram.get("sequence_on") or r.test or r.logger.status()["state"]!="idle":
            raise HTTPException(409,"Finish test and logging before changing automatic outputs")
        try:value=automatic_outputs.save_config(r.layout.folder("settings"),a)
        except ValueError as exc:raise HTTPException(400,str(exc)) from exc
        r.automatic_outputs.refresh()
        r.audit.add(user["name"],"automatic outputs configured",value)
        return {"config":value,"status":r.automatic_outputs.status()}

@app.get("/api/features")
async def read_features(user=Depends(require("view"))):
    return features.read(app.state.runtime.layout.folder("settings"))

@app.put("/api/features")
async def write_features(a:dict,user=Depends(require("configure"))):
    if user["role"]!="Admin":raise HTTPException(403,"Administrator required")
    r=app.state.runtime
    async with r.lock:
        try:value=features.save(r.layout.folder("settings"),a)
        except ValueError as exc:raise HTTPException(400,str(exc)) from exc
        r.audit.add(user["name"],"optional features updated",value)
        return value

@app.get("/api/settings")
async def get_settings(user=Depends(require("configure"))):return app.state.runtime.settings.value

@app.get("/api/popup-config")
async def popup_config(user=Depends(require("configure"))):
    return {"popups": app.state.runtime.settings.value["popups"]}

@app.get("/api/popup-config/capabilities")
def popup_capabilities(user=Depends(require("configure"))):
    return {"save_method":"POST","save_path":"/api/popup-config/save","revision":2}

@app.post("/api/popup-config/save")
@app.put("/api/popup-config")
async def edit_popup_config(request: Request, user=Depends(require("configure"))):
    r=app.state.runtime
    data=bytearray()
    async for chunk in request.stream():
        if len(data)+len(chunk)>POPUP_MAX_BYTES:raise HTTPException(413,"Popup catalog exceeds 4 MB")
        data.extend(chunk)
    import json
    try:
        payload=json.loads(data)
        if not isinstance(payload,dict) or set(payload)!={"popups","previous"}:raise ValueError("Invalid popup catalog")
        popups=normalize_popups(payload["popups"])
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError) as exc:
        raise HTTPException(400,str(exc)) from exc
    async with r.lock:
        if r.telegram.get("sequence_on") or r.logger.status()["state"]!="idle":
            raise HTTPException(409,"Finish the sequence and logging before saving popup configuration")
        if payload["previous"]!=r.settings.value["popups"]:
            raise HTTPException(409,"Popup master changed in another window. Reopen configuration before editing.")
        try:
            live_fields=[k for k,v in r.telegram.items() if type(v) in (int,float,str,bool)]
            popups=validate_popup_bindings(popups,r.settings.value["tags"],r.sim_plc.mapping["rows"],live_fields)
            saved=await asyncio.to_thread(r.settings.save,{**r.settings.value,"popups":popups})
        except (ValueError,TypeError,KeyError,AttributeError,OverflowError) as exc:
            raise HTTPException(400,str(exc)) from exc
        except OSError as exc:
            raise HTTPException(503,"Cannot write popup settings. Check disk space and write permissions in the Dashboard data folder.") from exc
        r.audit.add(user["name"],"popup configuration edited",len(popups))
    return {"popups":saved["popups"]}

@app.get("/api/popup-config/export")
async def popup_export(user=Depends(require("configure"))):
    try:content=export_popups(app.state.runtime.settings.value["popups"])
    except ValueError as exc:raise HTTPException(400,str(exc)) from exc
    return Response(content,media_type="text/csv",headers={"Content-Disposition":"attachment; filename=Popup_Master.csv"})

@app.get("/api/popup-config/template")
async def popup_template(user=Depends(require("configure"))):
    return Response(template_csv(), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=Popup_Master.csv"})

@app.post("/api/popup-config/import")
async def import_popup_config(request: Request, filename: str, user=Depends(require("configure"))):
    r = app.state.runtime
    def require_idle():
        if r.telegram.get("sequence_on") or r.logger.status()["state"] != "idle":
            raise HTTPException(409, "Finish the sequence and logging before importing a popup master")
    require_idle()
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > POPUP_MAX_BYTES:
            raise HTTPException(413, "Popup workbook exceeds 4 MB")
        data.extend(chunk)
    try:
        popups = await asyncio.to_thread(import_popups, bytes(data), filename)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(400, "Cannot read popup master. Check the file format and encoding.") from exc
    async with r.lock:
        require_idle()
        try:
            # Validate against the active mapping at commit time, after parsing the entire upload.
            live_fields = [k for k, v in r.telegram.items() if type(v) in (int, float, str, bool)]
            popups = validate_popup_bindings(popups, r.settings.value["tags"], r.sim_plc.mapping["rows"], live_fields)
            saved = await asyncio.to_thread(r.settings.save, {**r.settings.value, "popups": popups})
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        r.audit.add(user["name"], "popup master imported", len(popups))
    return {"popups": saved["popups"]}

@app.get("/api/popup-config/preview-media")
def preview_popup_media(kind:str,path:str,user=Depends(require("configure"))):
    """Engineer-only draft preview, using the same local media validation as runtime."""
    if kind not in MEDIA_TYPES:raise HTTPException(400,"Choose image or video")
    try:
        target=resolve_media(path,kind,app.state.runtime.data,ROOT/"frontend")
        if target.is_file():
            return FileResponse(target,headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"})
    except (ValueError,OSError,RuntimeError):
        pass
    raise HTTPException(404,"Media file unavailable")

@app.get("/api/popup-media/{popup_id}/{index}")
def popup_media(popup_id: int, index: int, user=Depends(require("view"))):
    r = app.state.runtime
    popup = next((p for p in r.settings.value["popups"] if p["id"] == popup_id and p["enabled"]), None)
    if not popup or not 0 <= index < len(popup["content"]):
        raise HTTPException(404, "Unknown popup media")
    item = popup["content"][index]
    if item["type"] not in MEDIA_TYPES:
        raise HTTPException(404, "Unknown popup media")
    try:
        path = resolve_media(item["path"], item["type"], r.data, ROOT / "frontend")
        if path.is_file():
            return FileResponse(path)
    except (ValueError, OSError, RuntimeError):
        pass
    raise HTTPException(404, "Configured media file is unavailable")

@app.put("/api/settings")
async def put_settings(a:dict,user=Depends(require("configure"))):
    r=app.state.runtime
    async with r.lock:
        if r.telegram.get("sequence_on") or r.logger.status()["state"]=="recording":raise HTTPException(409,"Finish active logging first")
        # Dedicated popup imports own the catalog, including when an older settings window saves.
        prior_barcode=r.settings.value["barcode"]
        try:result=r.settings.save({**a,"tags":a.get("tags",r.settings.value["tags"]),"popups":r.settings.value["popups"]})
        except (ValueError,KeyError,TypeError) as e:raise HTTPException(400,str(e))
        r.audit.add(user["name"],"configuration saved");return result

@app.put("/api/settings/{section}")
async def put_settings_section(section:str,a:dict,user=Depends(require("configure"))):
    """Merge only the requested section under the runtime lock, preserving other tools' changes."""
    groups={"logging":{"regular","critical"},"barcode":{"barcode"},"recipes":{"mapping"}}
    if section not in groups:raise HTTPException(404,"Unknown settings section")
    if set(a)!=groups[section]:raise HTTPException(400,"Only the selected settings section can be changed")
    r=app.state.runtime
    async with r.lock:
        if r.telegram.get("sequence_on") or r.logger.status()["state"]=="recording":raise HTTPException(409,"Finish active logging first")
        current=r.settings.value
        if section=="barcode":
            scanner=a["barcode"]
            if not isinstance(scanner,dict) or set(scanner)!=set(current["barcode"])-{"mapping"}:
                raise HTTPException(400,"Only scanner and capture settings may be changed")
            next_value={**current,"barcode":{**scanner,"mapping":current["barcode"]["mapping"]}}
        elif section=="recipes":
            mapping=a["mapping"]
            if not isinstance(mapping,dict) or any(not isinstance(k,str) or not k.strip() or not isinstance(v,str) or not v.strip() for k,v in mapping.items()):
                raise HTTPException(400,"Invalid barcode mapping")
            next_value={**current,"barcode":{**current["barcode"],"mapping":mapping}}
        else:
            next_value={**current,**a}
        try:result=r.settings.save(next_value)
        except (ValueError,KeyError,TypeError,AttributeError) as e:raise HTTPException(400,str(e))
        r.audit.add(user["name"],"configuration saved",section);return result

def require_model_access(user=Depends(require("view"))):
    if "models" not in user["tools"]:raise HTTPException(403,"Model selection access denied")
    return user

def model_catalog_response(r,value,user):
    return {**value,"revision":model_catalog.revision(value),
            "adapter_display_order":r.models.display_order(value),
            "can_edit":True,  # TEMPORARY: authenticated model viewers may edit
            "plc_bindings":model_catalog.bindings(r.sim_plc.mapping),
            "adapter_binding":model_catalog.adapter_binding(r.sim_plc.mapping),
            "serial_master":{"keys":sorted(r.settings.value["barcode"]["mapping"]),"start":r.settings.value["barcode"]["serial_start"],"length":r.settings.value["barcode"]["serial_length"]}}

@app.get("/api/model-catalog")
async def get_model_catalog(user=Depends(require_model_access)):
    r=app.state.runtime
    return model_catalog_response(r,r.models.read(),user)

@app.put("/api/model-catalog/adapter-layout")
async def save_adapter_layout(a:dict,user=Depends(require_model_access)):
    if set(a)!={"names","order"}:raise HTTPException(400,"Invalid adapter layout")
    r=app.state.runtime
    async with r.lock:
        previous=r.models.display_order()
        try:order=r.models.save_display_order(a["names"],a["order"])
        except (ValueError,OSError) as exc:raise HTTPException(409,str(exc)) from exc
        r.audit.add(user["name"],"adapter mimic layout saved",{"previous":previous,"order":order})
        return {"order":order}

@app.put("/api/model-catalog")
async def put_model_catalog(a:dict,user=Depends(require_model_access)):
    # TEMPORARY: require_model_access is sufficient for catalog editing.
    if set(a)-{"program_master"}!={"revision","models","write_to_plc"}:raise HTTPException(400,"Invalid model catalog fields")
    r=app.state.runtime
    async with r.lock:
        if r.telegram.get("sequence_on"):raise HTTPException(409,"Finish the active sequence before editing models")
        try:
            models=a["models"] if "program_master" in a else model_catalog.normalize_models(a["models"])
            if not isinstance(models,list) or any(not isinstance(m,dict) for m in models):raise ValueError("Invalid model variants")
            length=r.settings.value["barcode"]["serial_length"]
            if length and any(len(m["pattern"])!=length for m in models):
                raise ValueError(f"Serial master keys must contain {length} characters")
            value=r.models.edit(a["revision"],models,a["write_to_plc"],a.get("program_master"))
        except (ValueError,TypeError,KeyError) as exc:raise HTTPException(400,str(exc))
        r.model_selection_revision=getattr(r,"model_selection_revision",0)+1
        r.audit.add(user["name"],"model catalog saved",{"models":len(value["models"]),"write_to_plc":value["write_to_plc"]})
        return model_catalog_response(r,value,user)

@app.get("/api/model-catalog/adapters/template")
async def adapter_template(user=Depends(require_model_access)):
    names=app.state.runtime.models.read().get("adapter_names",[])
    return Response(await asyncio.to_thread(adapter_workbook.template,names),media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition":"attachment; filename=Adapter_Master.xlsx"})

@app.post("/api/model-catalog/adapters/export")
async def save_adapter_template(user=Depends(require_model_access)):
    r=app.state.runtime
    names=r.models.read().get("adapter_names",[])
    try:path=await asyncio.to_thread(adapter_workbook.save_template,r.layout.folder("downloads")/"adapter-exports",names)
    except OSError as exc:raise HTTPException(500,"Unable to save adapter workbook: "+str(exc)) from exc
    return {"path":str(path),"count":len(names)}

@app.post("/api/model-catalog/adapters")
async def import_model_adapters(request:Request,revision:str,user=Depends(require_model_access)):
    data=bytearray()
    async for chunk in request.stream():
        if len(data)+len(chunk)>adapter_workbook.LIMIT:raise HTTPException(413,"Adapter workbook exceeds 4 MB")
        data.extend(chunk)
    try:names=await asyncio.to_thread(adapter_workbook.import_xlsx,bytes(data))
    except Exception as exc:raise HTTPException(400,str(exc) if isinstance(exc,ValueError) else "Invalid adapter Excel workbook") from exc
    r=app.state.runtime
    async with r.lock:
        if r.telegram.get("sequence_on") or getattr(r,"pending_ack",None):
            raise HTTPException(409,"Finish the active sequence before importing adapters")
        try:value=r.models.import_adapters(revision,names)
        except (ValueError,OSError) as exc:raise HTTPException(409,str(exc)) from exc
        r.model_selection_revision=getattr(r,"model_selection_revision",0)+1
        r.audit.add(user["name"],"adapter master imported",{"count":len(names)})
        return model_catalog_response(r,value,user)

@app.post("/api/model-selection")
async def select_model(a:dict,user=Depends(require_model_access)):
    if set(a)-{"adapter_selection"}!={"revision","model","program"}:raise HTTPException(400,"Invalid model selection")
    r=app.state.runtime
    async with r.lock:
        value=r.models.read()
        try:
            if a["revision"]!=model_catalog.revision(value):raise ValueError("Model catalog changed; reload before selecting")
            selected=model_catalog.selection(value["models"],a["model"],a["program"])
            if value.get("adapter_names"):
                selected["adapter_selection"]=model_catalog.normalize_adapter_selection(a.get("adapter_selection"),len(value["adapter_names"]))
            elif "adapter_selection" in a:raise ValueError("Import adapter names first")
            # Do not change a preference while an already-prepared request awaits ACK.
            if getattr(r,"pending_ack",None):raise ValueError("Wait for the current PLC acknowledgement before changing the selection")
            value=r.models.select(value,selected)
        except (ValueError,RuntimeError,TypeError,KeyError,OSError) as exc:
            raise HTTPException(409,str(exc)) from exc
        r.model_selection_revision=getattr(r,"model_selection_revision",0)+1
        r.audit.add(user["name"],"model program selected",selected)
        return model_catalog_response(r,value,user)

def require_profile_editor(user=Depends(require("configure"))):
    if "profile" not in user["tools"]:raise HTTPException(403,"Profile access denied")
    return user

@app.get("/api/profile-catalog")
async def profile_catalog(user=Depends(require_profile_editor)):
    r=app.state.runtime
    return recipe_profiles.catalog(r.settings.value["recipes"],recipe_profiles.fields(r.sim_plc.mapping))

@app.put("/api/profile-catalog")
async def save_profile_catalog(a:dict,user=Depends(require_profile_editor)):
    r=app.state.runtime
    async with r.lock:
        if r.telegram.get("sequence_on") or r.logger.status()["state"]=="recording":
            raise HTTPException(409,"Finish active test and logging first")
        current=r.settings.value;recipes=current["recipes"]
        if a.get("revision")!=recipe_profiles.revision(recipes):raise HTTPException(409,"Profiles changed in another window. Reload before saving.")
        try:
            external=load_sources(r.layout.folder("downloads")/"download-sources.json",recipes)
            bindings=recipe_profiles.fields(r.sim_plc.mapping)
            updated=recipe_profiles.merge(recipes,a.get("profiles"),bindings,current["barcode"]["mapping"],external)
            for name,recipe in updated.items():
                if name not in recipes or recipe["profile"]!=recipes[name]["profile"]:
                    if isinstance(recipe["profile"],dict) and set(recipe["profile"])!=set(bindings):
                        raise ValueError("Profile must contain every mapped Recipe source")
                    r.sim_plc.prepare(recipe,["profile"])
            r.settings.save({**current,"recipes":updated})
        except (ValueError,TypeError,KeyError,OSError) as exc:raise HTTPException(400,str(exc))
        r.audit.add(user["name"],"profile catalog saved",list(updated))
        return recipe_profiles.catalog(updated,bindings)

@app.post("/api/profile-catalog/import")
async def parse_profile_file(request:Request,kind:str,user=Depends(require_profile_editor)):
    data=bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data)>recipe_profiles.MAX_FILE:raise HTTPException(413,"Profile file exceeds 4 MB")
    try:
        raw=data.decode("utf-8-sig")
        profiles=recipe_profiles.import_csv(raw) if kind=="csv" else json.loads(raw) if kind=="json" else None
        if not isinstance(profiles,list) or not profiles:raise ValueError("Expected a nonempty profile list")
        # Validate before returning editable drafts; saving rechecks revision and references.
        bindings=recipe_profiles.fields(app.state.runtime.sim_plc.mapping)
        normalized=recipe_profiles.merge({},profiles,bindings,{}, {})
        return recipe_profiles.catalog(normalized,bindings)["profiles"]
    except (ValueError,TypeError,KeyError,UnicodeError) as exc:raise HTTPException(400,str(exc))

@app.get("/api/profile-catalog/export")
async def export_profile_catalog(kind:str,user=Depends(require_profile_editor)):
    r=app.state.runtime
    profiles=recipe_profiles.catalog(r.settings.value["recipes"],recipe_profiles.fields(r.sim_plc.mapping))["profiles"]
    try:
        if kind=="csv":content=recipe_profiles.export_csv(profiles);mime="text/csv"
        elif kind=="json":
            if any(p["parameters"] is None for p in profiles):raise ValueError("Map legacy unnamed values before exporting")
            content=json.dumps(profiles,ensure_ascii=False,indent=2);mime="application/json"
        else:raise ValueError("Unknown profile export format")
    except ValueError as exc:raise HTTPException(400,str(exc))
    return Response(content,media_type=mime,headers={"Content-Disposition":"attachment; filename=Profiles."+kind})

# Sequence and interlock IDs are descriptions only; PLC addresses and logic are unchanged.
from .configuration import sequence_ids

def id_catalog(runtime):
    return sequence_ids.read(runtime.layout.folder("settings") / "sequence-ids.json",
        {"steps": runtime.profile.get("steps", {}), "interlocks": runtime.profile.get("interlocks", {})})

@app.get("/api/sequence-ids")
async def read_sequence_ids(user=Depends(require("configure"))):
    r=app.state.runtime
    value=id_catalog(r)
    return {"catalog":value,"restart_required":value!={"steps":r.profile.get("steps",{}),"interlocks":r.profile.get("interlocks",{})}}

@app.get("/api/sequence-ids/export")
async def export_sequence_ids(template:bool=False,user=Depends(require("configure"))):
    value={"steps":{},"interlocks":{}} if template else id_catalog(app.state.runtime)
    return Response(sequence_ids.export_xlsx(value),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition":"attachment; filename=Sequence_Interlock_IDs.xlsx"})

@app.post("/api/sequence-ids/preview")
async def preview_sequence_ids(request:Request,user=Depends(require("configure"))):
    data=bytearray()
    async for chunk in request.stream():
        if len(data)+len(chunk)>sequence_ids.LIMIT:raise HTTPException(413,"Workbook exceeds 4 MB")
        data.extend(chunk)
    try:return await asyncio.to_thread(sequence_ids.import_xlsx,bytes(data))
    except Exception as exc:raise HTTPException(400,str(exc) if isinstance(exc,ValueError) else "Invalid Excel workbook") from exc

@app.put("/api/sequence-ids")
async def save_sequence_ids(a:dict,user=Depends(require("configure"))):
    r=app.state.runtime
    async with r.lock:
        if r.telegram.get("sequence_on") or r.logger.status()["state"]!="idle" or (r.real and not r.read_healthy()):
            raise HTTPException(409,"Save only with the machine and recording idle, and valid PLC feedback")
        try:value=sequence_ids.save(r.layout.folder("settings")/"sequence-ids.json",a)
        except ValueError as exc:raise HTTPException(400,str(exc)) from exc
        r.audit.add(user["name"],"sequence/interlock descriptions saved",{"steps":len(value["steps"]),"interlocks":len(value["interlocks"])})
        return {"catalog":value,"restart_required":value!={"steps":r.profile.get("steps",{}),"interlocks":r.profile.get("interlocks",{})}}

@app.get("/api/download-sources")
async def get_download_sources(user=Depends(require("configure"))):
    r=app.state.runtime
    return load_sources(r.layout.folder("downloads")/"download-sources.json",r.settings.value["recipes"])

@app.post("/api/calibration/legacy-preview")
async def legacy_calibration_preview(a:dict,user=Depends(require("configure"))):
    from .configuration.legacy_calibration import read,mapped_values
    if set(a)!={"path"} or not isinstance(a["path"],str):
        raise HTTPException(400,"Select a calibration XLS file")
    r=app.state.runtime
    try:rows=await asyncio.to_thread(read,a["path"])
    except (OSError,ValueError) as exc:raise HTTPException(400,str(exc)) from exc
    try:
        values,bindings=mapped_values(rows,r.sim_plc.mapping)
        # Encoding validation only: no transport call, no PLC writes.
        r.sim_plc.prepare({"calibration":values},["calibration"])
        error=None
    except (ValueError,TypeError,KeyError) as exc:
        bindings=[];error=str(exc)
    return {"rows":rows,"bindings":bindings,"mapping_error":error}

@app.post("/api/setup/legacy-preview")
async def legacy_setup_preview(a:dict,user=Depends(require("configure"))):
    from .configuration.legacy_setup import read,mapped_values
    if set(a)!={"path"} or not isinstance(a["path"],str):
        raise HTTPException(400,"Select a miscellaneous XLS file")
    r=app.state.runtime
    try:data=await asyncio.to_thread(read,a["path"])
    except (OSError,ValueError) as exc:raise HTTPException(400,str(exc)) from exc
    try:
        values,bindings=mapped_values(data,r.sim_plc.mapping)
        r.sim_plc.prepare({"setup":values},["setup"])
        error=None
    except (ValueError,TypeError,KeyError) as exc:
        bindings=[];error=str(exc)
    return {"arrays":data,"bindings":bindings,"mapping_error":error}

@app.post("/api/setup/dtlg-preview")
async def dtlg_setup_preview(a:dict,user=Depends(require("configure"))):
    from .configuration.dtlg_setup import read,issues,mapped_values
    if set(a)!={"path"} or not isinstance(a["path"],str):raise HTTPException(400,"Select a LabVIEW datalog file")
    r=app.state.runtime
    try:arrays=await asyncio.to_thread(read,a["path"])
    except (OSError,ValueError) as exc:raise HTTPException(400,str(exc)) from exc
    warnings=issues(arrays)
    try:
        values=mapped_values(arrays,r.sim_plc.mapping)
        r.sim_plc.prepare(values,["setup","trip_limits"])
        error=None
    except (ValueError,TypeError,KeyError) as exc:error=str(exc)
    return {"arrays":arrays,"warnings":warnings,"mapping_error":error}

@app.put("/api/download-sources")
async def put_download_sources(a:dict,user=Depends(require("configure"))):
    r=app.state.runtime
    async with r.lock:
        if r.telegram.get("sequence_on"):raise HTTPException(409,"Stop the sequence first")
        try:value=save_sources(r.layout.folder("downloads")/"download-sources.json",a,r.settings.value["recipes"])
        except (ValueError,TypeError,KeyError) as exc:raise HTTPException(400,str(exc))
        r.audit.add(user["name"],"Download source paths saved",list(value))
        return value

@app.get("/api/plc/connection")
async def plc_connection(user=Depends(require("configure"))):
    r=app.state.runtime
    folder=r.layout.folder("plc")
    draft_path=folder/"plc-connection-draft.json"
    configured=load_connection(folder/"plc-connection.json")
    draft=load_connection(draft_path) if draft_path.exists() else None
    return {"configuration":configured,
            "draft":draft if draft!=configured else None,
            "map_saved":(folder/"real-active-map.json").is_file(),
            "connection_api_revision":3,
            "active_mode":"real_slmp" if r.real else "virtual_slmp" if r.virtual else "simulator",
            "hardware_enabled":r.real,"writes_enabled":r.writes_enabled(),
            "commissioning_errors":r.write_commissioning_issues(automatic=True) if r.real else [],
            "commissioning_warnings":r.write_commissioning_warnings() if r.real else [],
            "remember_write_approval":r.remember_write_approval if r.real else False}

@app.put("/api/plc/connection/draft")
async def save_plc_connection_draft(a:dict,user=Depends(require("configure"))):
    """Persist network settings independently of activation or map approval."""
    r=app.state.runtime
    try:
        checked=validate_connection(a)
        if demo_mode(ROOT) and checked["engine"]!="internal":raise HTTPException(403,"Demo edition supports the internal simulator only")
        if checked["engine"]=="real_slmp" and user["role"]!="Admin":
            raise HTTPException(403,"Administrator approval required for real PLC settings")
        async with r.lock:
            result=save_connection(r.layout.folder("plc")/"plc-connection-draft.json",checked)
            r.audit.add(user["name"],"PLC connection settings saved offline",result["engine"])
    except (ValueError,TypeError,KeyError) as exc:raise HTTPException(400,str(exc)) from exc
    except OSError:raise HTTPException(503,"Cannot save PLC connection settings") from None
    return {"draft":result,"applied":False}

@app.put("/api/plc/connection")
async def update_plc_connection(a:dict,user=Depends(require("configure"))):
    r=app.state.runtime
    async with r.lock:
        if r.telegram.get("sequence_on") or r.test or r.pending_ack or r.logger.status()["state"]=="recording":
            raise HTTPException(409,"Finish the test, pending handshake and logging before applying communication settings")
        try:
            a=dict(a);a.pop("confirm_real_map",None)
            checked=validate_connection(a)
            if demo_mode(ROOT) and checked["engine"]!="internal":raise HTTPException(403,"Demo edition supports the internal simulator only")
            if checked["engine"]=="real_slmp":
                if user["role"]!="Admin":raise HTTPException(403,"Administrator approval required for real PLC mode")
                # Network configuration is independent of the hardware tag map.
                # RealTransport always starts with writes disabled.
            if r.real and checked!=r.running_connection:r.revoke_write_approval();r.invalidate_read()
            result=save_connection(r.layout.folder("plc")/"plc-connection.json",checked)
            # Draft cleanup is optional; failure must not undo successful activation.
            try:(r.layout.folder("plc")/"plc-connection-draft.json").unlink(missing_ok=True)
            except OSError:pass
        except (ValueError,TypeError,KeyError) as e:raise HTTPException(400,str(e))
        r.audit.add(user["name"],"PLC communication draft saved",result["protocol"])
        return {"configuration":result,"active_mode":"real_slmp" if r.real else "virtual_slmp" if r.virtual else "simulator","hardware_enabled":r.real,"writes_enabled":r.writes_enabled()}

@app.put("/api/plc/write-enable")
async def plc_write_enable(a:dict,user=Depends(require("configure"))):
    r=app.state.runtime
    if user["role"]!="Admin":raise HTTPException(403,"Administrator approval required")
    if not r.real:raise HTTPException(409,"Real PLC mode is not active")
    async with r.lock:
        if a=={"enable":False}:
            r.revoke_write_approval();r.heartbeat_status="read-only"
        elif a in ({"enable":True},{"enable":True,"confirmed":True}):
            issues=r.write_commissioning_issues(automatic=True)
            if issues:raise HTTPException(409,"; ".join(issues))
            r.arm_commissioned_writes()
        else:raise HTTPException(400,"Expected enable true or false")
        r.audit.add(user["name"],"Real PLC write enable changed",r.writes_enabled())
        return {"writes_enabled":r.writes_enabled(),"remember_write_approval":r.remember_write_approval,"commissioning_errors":r.write_commissioning_issues(automatic=True),"commissioning_warnings":r.write_commissioning_warnings()}

@app.get("/api/sim/digital")
async def sim_digital(user=Depends(require("simulate"))):
    r=app.state.runtime
    if r.virtual or "configure" not in user["permissions"]:raise HTTPException(403,"Use separate Virtual PLC")
    return {"groups":r.sim_plc.digital_cache,"connected":bool(r.telegram.get("connected") and not r.error)}

@app.put("/api/sim/digital")
async def set_sim_digital(a:dict,user=Depends(require("simulate"))):
    r=app.state.runtime
    if r.virtual or "configure" not in user["permissions"]:raise HTTPException(403,"Use separate Virtual PLC")
    async with r.lock:
        if not r.telegram.get("connected") or r.error:raise HTTPException(409,"Simulator disconnected")
        try:r.sim_plc.set_digital(a)
        except (ValueError,TypeError,KeyError) as e:raise HTTPException(400,str(e))
        r.audit.add(user["name"],"simulated digital feedback changed",a)
        return {"ok":True}

@app.get("/api/tags/demo")
async def demo_tag_map(user=Depends(require("configure"))):
    """Return a complete synthetic Virtual PLC template; never apply it to hardware."""
    return demo_map(app.state.runtime.profile)

@app.get("/api/tags/demo-io")
async def demo_io_map(user=Depends(require("configure"))):
    if app.state.runtime.real:raise HTTPException(403,"Demo addresses disabled in real PLC mode")
    mapping=demo_map(app.state.runtime.profile)
    return {"blocks":{k:v for k,v in mapping["blocks"].items() if k in ("di","do","ai","ao")},"rows":[r for r in mapping["rows"] if r["sheet"] in ("DI","DO","AI","AO")]}

@app.get("/api/tags/editor")
async def tag_editor(user=Depends(require("configure"))):
    r=app.state.runtime
    draft=MappingDraft(r.layout.folder("plc")/"slmp-map-draft.json",r.profile)
    return {"simulator":r.settings.value["tags"],"slmp":draft.load() if draft.path.exists() else demo_map(r.profile),"slmp_saved":draft.path.exists(),"hardware":MappingDraft(r.layout.folder("plc")/"real-active-map.json",r.profile,partial=True).load(),"active":r.sim_plc.mapping,"real":r.real,"active_mode":"real_slmp" if r.real else "virtual_slmp" if r.virtual else "internal"}

async def save_real_tag_map(r,value):
    """Validate once, activate when the real engine is running, otherwise save offline."""
    candidate=RealPLC(value)
    file=MappingDraft(r.layout.folder("plc")/"real-active-map.json",r.profile,partial=True)
    if not r.real:
        file.save(candidate.mapping)
        return False
    display=DisplayConfig(r.layout.folder("display"),r.profile,parameter_catalog(r.profile,candidate.mapping,real=True))
    await apply_real_map(r,candidate,display,file.save)
    return True

async def apply_simulator_tag_map(r,candidate):
    await require_quiescent(r)
    if not r.telegram.get("connected"):
        raise MapReloadBlocked("Connected idle simulator required")
    if r.virtual:
        snapshot=await r.transport.exchange({"action":"poll"},candidate)
    else:
        snapshot=candidate.decode(r.telegram)
    idle_feedback(snapshot)
    new_display=DisplayConfig(r.layout.folder("display"),r.profile,parameter_catalog(r.profile,candidate.mapping))
    r.mapping_file.save(candidate.mapping)
    candidate.write_guard=r.require_healthy_read
    candidate.heartbeat_guard=r.require_communication_write
    if r.virtual:
        candidate.wire=r.transport.client;candidate.wire_failure=r.invalidate_read
    r.heartbeat_due=0.0;r.pc_heartbeat=None;r.heartbeat_status="waiting"
    r.display_config=new_display
    r.sim_plc=candidate;r.telegram=snapshot;r.transfer_receipts=[];r.sim_writes={};r.pending_ack=None
    r.io_diagnostics.plans.clear()
    r.map_revision+=1

@app.put("/api/tags/editor")
async def save_tag_editor(a:dict,user=Depends(require("configure"))):
    r=app.state.runtime
    async with r.map_lock,r.lock:
        if r.telegram.get("sequence_on") or r.logger.status()["state"]=="recording":
            raise HTTPException(409,"Finish active logging first")
        applied=False
        try:
            if a["mode"]=="simulator":
                rows=validate_tags(a["value"])
                r.settings.save({**r.settings.value,"tags":rows})
                applied=not r.virtual
            elif a["mode"]=="slmp":
                draft=MappingDraft(r.layout.folder("plc")/"slmp-map-draft.json",r.profile)
                draft.save(a["value"])
                if not r.real and r.virtual:
                    await apply_simulator_tag_map(r,SimPLC(a["value"]))
                    applied=True
            elif a["mode"]=="hardware":
                if user["role"]!="Admin":raise HTTPException(403,"Administrator required")
                applied=await save_real_tag_map(r,a["value"])
            else:raise ValueError("Unknown mapping mode")
        except (ValueError,KeyError,TypeError) as e:raise HTTPException(400,str(e))
        except (MapReloadBlocked,RuntimeError,EOFError,OSError) as e:raise HTTPException(409,str(e) or "PLC map activation failed")
        r.audit.add(user["name"],"tag mapping saved",{"mode":a["mode"],"applied":applied})
        return {"ok":True,"applied":applied,"map_revision":r.map_revision}

@app.post("/api/tags/apply-simulator")
async def apply_simulator_mapping(user=Depends(require("configure"))):
    r=app.state.runtime
    if r.real:raise HTTPException(409,"Select Real PLC tags and save to apply the hardware map")
    async with r.map_lock,r.lock:
        draft=MappingDraft(r.layout.folder("plc")/"slmp-map-draft.json",r.profile)
        try:
            candidate=SimPLC(draft.load() if draft.path.exists() else demo_map(r.profile))
            await apply_simulator_tag_map(r,candidate)
        except (ValueError,KeyError,TypeError) as exc:raise HTTPException(400,str(exc))
        except (MapReloadBlocked,RuntimeError,EOFError,OSError) as exc:raise HTTPException(409,str(exc) or "Simulator map activation failed")
        r.audit.add(user["name"],"simulator array map applied")
        return {"ok":True,"applied":True,"map_revision":r.map_revision}

@app.get("/api/tags/workbook")
async def tags_export(mode:str="simulator",group:str|None=None,user=Depends(require("configure"))):
    r=app.state.runtime
    if group is not None:
        if mode=="hardware" and user["role"]!="Admin":raise HTTPException(403,"Administrator required")
        try:
            if mode=="slmp":
                draft=MappingDraft(r.layout.folder("plc")/"slmp-map-draft.json",r.profile)
                value=draft.load() if draft.path.exists() else demo_map(r.profile)
            elif mode=="hardware":
                value=MappingDraft(r.layout.folder("plc")/"real-active-map.json",r.profile,partial=True).load()
            elif mode=="simulator":value=r.settings.value["tags"]
            else:raise ValueError("Unknown workbook mode")
            content=await asyncio.to_thread(export_group,value,mode,group)
        except (ValueError,TypeError,KeyError) as exc:raise HTTPException(400,str(exc))
        return Response(content,media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",headers={"Content-Disposition":"attachment; filename=PLC_"+group+"_Tags.xlsx"})
    if mode=="slmp":
        draft=MappingDraft(r.layout.folder("plc")/"slmp-map-draft.json",r.profile)
        content=await asyncio.to_thread(export_plc_map,draft.load() if draft.path.exists() else demo_map(r.profile))
        name="PLC_SLMP_Tags.xlsx"
    elif mode=="hardware":
        draft=MappingDraft(r.layout.folder("plc")/"real-active-map.json",r.profile,partial=True)
        content=await asyncio.to_thread(partial(export_plc_map,partial=True),draft.load());name="PLC_Real_Tags.xlsx"
    elif mode=="simulator":
        content=await asyncio.to_thread(export_tags,r.settings.value["tags"]);name="PLC_Tags.xlsx"
    else:raise HTTPException(400,"Unknown workbook mode")
    return Response(content,media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",headers={"Content-Disposition":"attachment; filename="+name})

@app.post("/api/tags/workbook/group-preview")
async def preview_tag_group(request:Request,mode:str,group:str,user=Depends(require("configure"))):
    """Validate a single group in the current editor draft; never save or touch PLC."""
    import base64,json
    if mode=="hardware" and user["role"]!="Admin":raise HTTPException(403,"Administrator required")
    data=bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data)>12*1024*1024:raise HTTPException(413,"Workbook or editor draft too large")
    try:
        a=json.loads(data)
        if set(a)!={"file","value","strategy"}:raise ValueError("Invalid group import request")
        decoded=base64.b64decode(a["file"],validate=True)
        result=await asyncio.to_thread(import_group,decoded,mode,group,a["value"],a["strategy"])
        if mode=="hardware":RealPLC(result["value"])
    except (ValueError,TypeError,KeyError,OverflowError) as exc:raise HTTPException(400,str(exc))
    except Exception:raise HTTPException(400,"Invalid tag workbook")
    return result

@app.put("/api/tags/workbook")
async def tags_import(request:Request,mode:str="simulator",user=Depends(require("configure"))):
    r=app.state.runtime
    data=bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data)>4*1024*1024:raise HTTPException(413,"Workbook too large")
    if mode not in ("simulator","slmp","hardware"):raise HTTPException(400,"Unknown workbook mode")
    if mode=="hardware" and user["role"]!="Admin":raise HTTPException(403,"Administrator required")
    parser=partial(import_plc_map,partial=True) if mode=="hardware" else import_plc_map if mode=="slmp" else import_tags
    try:
        rows=await asyncio.to_thread(parser,bytes(data))
        if mode=="hardware":RealPLC(rows)
    except ValueError as e:raise HTTPException(400,str(e))
    except Exception:raise HTTPException(400,"Invalid tag workbook")
    async with r.map_lock,r.lock:
        if r.telegram.get("sequence_on") or r.logger.status()["state"]=="recording":raise HTTPException(409,"Finish active logging first")
        applied=False
        try:
            if mode=="slmp":
                MappingDraft(r.layout.folder("plc")/"slmp-map-draft.json",r.profile).save(rows)
                if not r.real and r.virtual:
                    await apply_simulator_tag_map(r,SimPLC(rows))
                    applied=True
                count=len(rows["rows"])
            elif mode=="hardware":
                applied=await save_real_tag_map(r,rows)
                count=len(rows["rows"])
            else:
                r.settings.save({**r.settings.value,"tags":rows});count=len(rows)
                applied=not r.virtual
        except (ValueError,KeyError,TypeError) as exc:raise HTTPException(400,str(exc))
        except (MapReloadBlocked,RuntimeError,EOFError,OSError) as exc:raise HTTPException(409,str(exc) or "PLC map activation failed")
        r.audit.add(user["name"],"tag workbook imported",{"mode":mode,"count":count,"applied":applied})
    return {"count":count,"applied":applied,"map_revision":r.map_revision}

@app.get("/api/users")
async def users(user=Depends(require("users"))):return app.state.runtime.accounts.list()

@app.post("/api/users")
async def put_user(a:dict,user=Depends(require("users"))):
    r=app.state.runtime
    try:await asyncio.to_thread(r.accounts.create,user["name"],a["name"],a["password"],a["role"],a["permissions"],a.get("tools"))
    except (ValueError,KeyError,TypeError) as e:raise HTTPException(400,str(e))
    r.audit.add(user["name"],"user created",a["name"]);return {"ok":True}

@app.put("/api/users")
async def edit_user(a:dict,user=Depends(require("users"))):
    r=app.state.runtime
    if r.telegram.get("sequence_on"):raise HTTPException(409,"Finish the active test before changing accounts")
    try:await asyncio.to_thread(r.accounts.edit,user["name"],a["name"],a.get("password",""),a["role"],a["permissions"],a.get("tools"))
    except (ValueError,KeyError,TypeError) as e:raise HTTPException(400,str(e))
    r.audit.add(user["name"],"user edited",a["name"]);return {"ok":True}

@app.delete("/api/users")
async def delete_user(a:dict,user=Depends(require("users"))):
    r=app.state.runtime
    if r.telegram.get("sequence_on"):raise HTTPException(409,"Finish the active test before deleting accounts")
    try:await asyncio.to_thread(r.accounts.delete,user["name"],a["name"])
    except (ValueError,KeyError,TypeError) as e:raise HTTPException(400,str(e))
    r.audit.add(user["name"],"user deleted",a["name"]);return {"ok":True}

@app.get("/api/reports")
async def reports(user=Depends(require("reports"))):
    r=app.state.runtime;return await r.db(r.store.history)

@app.post("/api/reports/query")
async def report_query(a:dict,user=Depends(require("reports"))):
    r=app.state.runtime
    try:
        f=press_reports.filters(a.get("filters",{}))
        if a.get("choices") is True:
            return press_reports.demo_rows(f,with_choices=True) if a.get("demo") is True else await r.db(press_reports.query_with_choices,r.store,f)
        rows=press_reports.demo_rows(f) if a.get('demo') is True else await r.db(press_reports.query,r.store,f)
        return {"rows":rows,"summary":press_reports.summary(rows,f)}
    except ValueError as e:raise HTTPException(400,str(e)) from e

@app.post("/api/reports/nlp")
async def report_nlp(a:dict,user=Depends(require("reports"))):
    if not features.read(app.state.runtime.layout.folder("settings"))["nlp_enabled"]:
        raise HTTPException(403,"Report NLP is disabled by the administrator")
    try:return press_reports.interpret(a.get("query"),a.get("previous"))
    except (ValueError,TypeError,AttributeError) as e:raise HTTPException(400,"Invalid report request: "+str(e)) from e

@app.post("/api/reports/bulk/{fmt}")
async def report_bulk(fmt:str,a:dict,user=Depends(require("reports"))):
    if fmt not in ("xlsx","pdf"):raise HTTPException(400,"Unknown export format")
    r=app.state.runtime
    try:
        f=press_reports.filters(a.get("filters",{}));mode=a.get("mode","reports")
        if mode not in ("reports","summary","spc"):raise ValueError("Invalid report mode")
        rows=press_reports.demo_rows(f) if a.get('demo') is True else await r.db(press_reports.query,r.store,f)
        if a.get("demo") is True and mode=="reports" and len(rows)==1:
            rows[0]["servo_curves"]=servo_curves.demo_curves(rows[0])
        if fmt=="pdf" and mode=="reports" and len(rows)>1000:raise ValueError("Narrow PDF export to at most 1000 tests")
        content=await asyncio.to_thread(report_exports.export_excel if fmt=="xlsx" else report_exports.export_pdf,rows,mode,{**f,"demo_data":"SYNTHETIC - NOT FOR PRODUCTION"} if a.get("demo") is True else f)
    except ValueError as e:raise HTTPException(400,str(e)) from e
    return Response(content,media_type="application/pdf" if fmt=="pdf" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",headers={"Content-Disposition":f"attachment; filename={report_paths.export_filename(rows,mode,f,fmt,a.get('demo') is True)}"})

@app.get("/api/reports/{uid}")
async def detail(uid:str,user=Depends(require("reports"))):
    r=app.state.runtime;data=await r.db(r.store.detail,uid)
    if data is None:raise HTTPException(404,"Not found")
    return {**data,"inspection":press_reports.inspection(data)}

@app.get("/api/reports/{uid}/servo-curves")
async def individual_servo_curves(uid:str,demo:bool=False,user=Depends(require("reports"))):
    if demo:
        curves=await asyncio.to_thread(servo_curves.demo_report_curves,uid)
        if curves is None:raise HTTPException(404,"Demo report not found")
        return curves
    r=app.state.runtime;data=await r.db(r.store.detail,uid)
    if data is None:raise HTTPException(404,"Not found")
    return await asyncio.to_thread(servo_curves.report_curves,data["general"])

@app.get("/api/reports/{uid}/export/{fmt}")
async def report_export(uid:str,fmt:str,user=Depends(require("reports"))):
    data=await detail(uid,user)
    if fmt in ("xlsx","pdf"):
        data["inspection"]["servo_curves"]=await asyncio.to_thread(servo_curves.report_curves,data["general"])
    if fmt=="xlsx":
        content=await asyncio.to_thread(report_exports.export_excel,[data["inspection"]],"reports",{});mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    elif fmt=="pdf":content=await asyncio.to_thread(report_exports.export_pdf,[data["inspection"]],"reports",{});mime="application/pdf"
    else:raise HTTPException(400,"Unknown export format")
    return Response(content,media_type=mime,headers={"Content-Disposition":f"attachment; filename={report_paths.export_filename([data['inspection']],'reports',{},fmt)}"})

@app.get("/api/logs")
async def logs(user=Depends(require("logs"))):
    return await asyncio.to_thread(viewers.manifests,app.state.runtime.layout.folder("logs"))

@app.get("/api/logs/{ident}")
async def log_data(ident:str,channels:str="",start:int=0,count:int=1000,user=Depends(require("logs"))):
    try:return await asyncio.to_thread(viewers.tdms_view,app.state.runtime.layout.folder("logs"),ident,channels.split(",") if channels else [],start,count)
    except ValueError as e:raise HTTPException(400,str(e))

@app.get("/api/logs/{ident}/export/{fmt}")
async def log_export(ident:str,fmt:str,channels:str="",start:int=0,count:int=1000,user=Depends(require("logs"))):
    d=await log_data(ident,channels,start,count,user)
    if fmt=="xlsx":
        content=await asyncio.to_thread(viewers.excel,d["channels"],d["rows"]);mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    elif fmt=="txt":
        content="\t".join(d["channels"])+"\n"+"\n".join("\t".join(map(str,row)) for row in d["rows"]);mime="text/plain"
    else:raise HTTPException(400,"Unknown export")
    return Response(content,media_type=mime,headers={"Content-Disposition":f"attachment; filename=data.{fmt}"})

@app.get("/api/audit")
async def events(user=Depends(require("users"))):return app.state.runtime.audit.tail()

@app.post("/api/backup")
async def backup(user=Depends(require("backup"))):
    r=app.state.runtime
    if r.backend!="sqlite":
        from .storage.backup import backup_relational
        async with r.lock:
            if r.telegram.get("sequence_on") or r.logger.status()["state"]=="recording":
                raise HTTPException(409,"Finish active logging before server backup")
            try:
                ident=await r.db(backup_relational,r.store,r.layout.folder("backups"))
            except Exception:raise HTTPException(503,"Server backup failed; archive not published")
            r.audit.add(user["name"],"server database backup",ident)
            return {"file":ident,"verified":True}
    def copy_db():
        target=r.layout.folder("backups");target.mkdir(exist_ok=True)
        folder=target/uuid.uuid4().hex;folder.mkdir()
        dst=folder/"sim.sqlite"
        with closing(sqlite3.connect(dst)) as out:r.store.db.backup(out)
        for source in r.layout.folder("database").glob("general_performance_*.sqlite"):
            with closing(sqlite3.connect(source.resolve().as_uri()+"?mode=ro",uri=True)) as src, closing(sqlite3.connect(folder/source.name)) as out:src.backup(out)
        for path in folder.glob("*.sqlite"):
            with closing(sqlite3.connect(path)) as check:
                if check.execute("PRAGMA integrity_check").fetchone()[0]!="ok":raise RuntimeError("Backup integrity failure")
        return folder.name
    return {"file":await r.db(copy_db)}

@app.websocket("/ws")
async def stream(ws:WebSocket):
    r=app.state.runtime
    origin=ws.headers.get("origin")
    if (origin and origin!=str(ws.base_url).rstrip("/").replace("ws://","http://").replace("wss://","https://")) or not dashboard_identity(ws):
        await ws.close(code=1008);return
    await ws.accept()
    try:
        while True:
            user=dashboard_identity(ws)
            if not user or "view" not in user["permissions"]:
                await ws.close(code=1008);return
            with r.probes.measure("Display","UI.STREAM",r.key()):await ws.send_json(r.state())
            await asyncio.sleep(r.profile["screen_ms"]/1000)
    except (WebSocketDisconnect,RuntimeError):pass
