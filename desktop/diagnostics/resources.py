"""Sample process resource usage off the PLC path."""
import psutil
import shutil
from time import monotonic

def disk_health(free,total):
    """Advisory only: never stop a machine or delete logs automatically."""
    if total<=0 or not 0<=free<=total:return {"disk_state":"unknown","disk_free_percent":None}
    percent=100*free/total
    state="critical" if percent<=5 or free<=1024**3 else "warning" if percent<=15 or free<=5*1024**3 else "healthy"
    return {"disk_state":state,"disk_free_percent":round(percent,2)}

def network_rates(previous,current,elapsed):
    if not previous or elapsed<=0:return {"network_tx_bps":None,"network_rx_bps":None}
    return {key:round((current[counter]-previous[counter])/elapsed,1)
            if current[counter]>=previous[counter] else None
            for key,counter in (("network_tx_bps","network_sent"),("network_rx_bps","network_received"))}
class ResourceMonitor:
    def __init__(self,root):
        self.root=root;self.process=psutil.Process();self.last=0;self.cached={}
        self.process.cpu_percent(None);psutil.cpu_percent(None)
    def read(self):
        t=monotonic()
        if t-self.last>=1:
            d=shutil.disk_usage(self.root);n=psutil.net_io_counters()
            previous=self.cached
            self.cached={"process_cpu":self.process.cpu_percent(None),"system_cpu":psutil.cpu_percent(None),
                         "process_rss":self.process.memory_info().rss,"system_ram":psutil.virtual_memory().percent,
                         "disk_free":d.free,"disk_total":d.total,"network_sent":n.bytes_sent,"network_received":n.bytes_recv}
            self.cached.update(disk_health(d.free,d.total))
            self.cached.update(network_rates(previous,self.cached,t-self.last))
            self.last=t
        return self.cached
