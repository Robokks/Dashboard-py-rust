"""Sample process resource usage off the PLC path."""
import psutil
import shutil
from time import monotonic
class ResourceMonitor:
    def __init__(self,root):
        self.root=root;self.process=psutil.Process();self.last=0;self.cached={}
        self.process.cpu_percent(None);psutil.cpu_percent(None)
    def read(self):
        t=monotonic()
        if t-self.last>=1:
            d=shutil.disk_usage(self.root);n=psutil.net_io_counters()
            self.cached={"process_cpu":self.process.cpu_percent(None),"system_cpu":psutil.cpu_percent(None),
                         "process_rss":self.process.memory_info().rss,"system_ram":psutil.virtual_memory().percent,
                         "disk_free":d.free,"disk_total":d.total,"network_sent":n.bytes_sent,"network_received":n.bytes_recv}
            self.last=t
        return self.cached
