"""Advisory engine monitoring. No automatic PLC writes or restarts."""
def task_state(task):
    if task is None:return "starting"
    if task.cancelled():return "stopped"
    if task.done():return "failed" if task.exception() else "stopped"
    return "running"

def thread_state(worker):
    if worker is None:return "starting"
    thread=getattr(worker,"thread",None)
    return "running" if thread is not None and thread.is_alive() else "stopped"

def observe(runtime):
    logger=getattr(runtime,"logger",None)
    outputs=getattr(runtime,"automatic_outputs",None)
    health=logger.status() if logger else {}
    reports=outputs.status() if outputs else {}
    return {
        "plc_poll":task_state(getattr(runtime,"task",None)),
        "plc_feedback":"healthy" if runtime.read_healthy() else "unavailable",
        "command_service":task_state(getattr(runtime,"command_task",None)),
        "resource_monitor":task_state(getattr(runtime,"resource_task",None)),
        "logger":"error" if health.get("error") else thread_state(logger),
        "automatic_outputs":"error" if reports.get("error") else thread_state(outputs),
        "database":"error" if getattr(runtime,"db_error",None) else "no_reported_error",
    }
