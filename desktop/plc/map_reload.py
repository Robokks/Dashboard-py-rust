"""Live tag-map activation at an exclusive acquisition/command boundary.

The caller holds the poll-cycle and command locks for the entire operation.
No candidate PLC write is performed. A failed candidate never replaces the
persisted or running map, and normal write recovery requires fresh feedback.
"""
import asyncio


class MapReloadBlocked(RuntimeError):
    pass


def idle_feedback(snapshot, *, require_controls=True):
    if snapshot.get("sequence_on") is True or snapshot.get("bench_status")==1:
        raise MapReloadBlocked("Stop the machine sequence before applying PLC tags")
    command=snapshot.get("pc_command")
    if command is not None and command!=0:
        raise MapReloadBlocked("Wait for the PLC command to return to zero before applying tags")
    if require_controls and (snapshot.get("connected") is not True
            or snapshot.get("sequence_on") is not False or type(command) is not int or command!=0):
        raise MapReloadBlocked("Confirmed Sequence OFF and PLC command 0 required to apply tags")


async def require_quiescent(runtime):
    if runtime.test or runtime.pending_ack:
        raise MapReloadBlocked("Finish the active test and pending PLC acknowledgement first")
    if runtime.telegram.get("sequence_on") is True:
        raise MapReloadBlocked("Stop the sequence before applying PLC tags")
    # The poll lock prevents new entries; allow an already queued idle
    # snapshot to drain before checking the actual logger state.
    for _ in range(40):
        if not runtime.logger.queue.unfinished_tasks:break
        await asyncio.sleep(.025)
    health=runtime.logger.status()
    if (runtime.logger.queue.unfinished_tasks or health.get("state")=="recording"
            or health.get("regular") or health.get("critical")):
        raise MapReloadBlocked("Wait for regular and critical logging (including stop delay) to finish")


def healthy_candidate(candidate):
    return not candidate.acquisition.cycle_failed and all(
        s["quality"] in ("good","not_configured") for s in candidate.acquisition.status.values())


async def apply_real_map(runtime,candidate,display,persist):
    await require_quiescent(runtime)
    old=runtime.sim_plc
    if candidate.mapping==old.mapping:
        persist(candidate.mapping)
        return False
    # A normal live reload preserves the administrator's prior write preference.
    # Do not grant writes to someone who explicitly disabled them.
    was_writable=runtime.transport.client.allow_write
    runtime.invalidate_read()
    # Validate current machine state using the OLD addressing before probing
    # the new map. An uncommissioned initial map may lack these bindings.
    old_controls={"sequence_on","pc_command"}<=set(old.aliases)
    if old_controls or old.plan.telegram is not None:
        previous=await runtime.transport.exchange({"action":"poll"},old)
        old_telegram_good=old.acquisition.status["Telegram"]["quality"]=="good"
        if old_controls and not old_telegram_good and was_writable:
            raise MapReloadBlocked("Current PLC feedback is incomplete; retry after communication recovers")
        # A broken old map may be repaired without restarting if its writes
        # were already inhibited. The new map must still prove sequence OFF.
        idle_feedback(previous,require_controls=old_controls and old_telegram_good)
    # Candidate reads are isolated in the candidate object and never published
    # under the old tag definitions.
    snapshot=await runtime.transport.exchange({"action":"poll"},candidate)
    if not healthy_candidate(candidate):
        raise MapReloadBlocked("New PLC map readback failed; previous configuration retained")
    if not {"sequence_on","pc_command"}<=set(candidate.aliases):
        raise MapReloadBlocked("Map Sequence ON/OFF and PLC command before applying real PLC tags")
    idle_feedback(snapshot)
    if snapshot.get("control_values_valid") is not True:
        raise MapReloadBlocked("New PLC control feedback is invalid; previous configuration retained")
    candidate.write_guard=runtime.require_healthy_read
    candidate.heartbeat_guard=runtime.require_communication_write
    candidate.ack_consumed_verifier=runtime.verify_consumed_ack
    candidate.wire=runtime.transport.client
    candidate.wire_failure=runtime.invalidate_write
    # Atomic disk write before publishing; no await between persistence and
    # installing the new acquisition plan/cache.
    persist(candidate.mapping)
    runtime.sim_plc=candidate
    runtime.telegram=snapshot
    runtime.display_config=display
    runtime.io_diagnostics.plans.clear()
    runtime.transfer_receipts=[];runtime.sim_writes={}
    runtime.fault_gap=True
    runtime.fault_observed=None
    runtime.acknowledged_faults.clear()
    runtime.heartbeat_due=0.0
    runtime.command_latch.invalidate()
    runtime.scan_key=None;runtime.barcode_occurrence=None;runtime.scan_fields={}
    runtime.scan_attempt=0;runtime.barcode_rejection=None
    runtime.scanner.generation=None
    runtime.popup_manager.observe(runtime.settings.value,{})
    runtime.map_revision+=1
    # Invalidate the health latch again: the next normal poll performs the
    # existing restore-write approval and observes a fresh command zero.
    runtime.invalidate_read()
    return True
