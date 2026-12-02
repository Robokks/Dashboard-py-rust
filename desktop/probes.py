"""Bounded diagnostic probes. Never store credentials or arbitrary request payloads."""
from collections import deque
from time import monotonic_ns
from contextlib import contextmanager
class Probes:
    def __init__(self):
        self.events=deque(maxlen=200)
        self.metrics={}
    @contextmanager
    def measure(self,engine,point,tracking_id):
        """Measure wall execution separately from configured loop period."""
        start=monotonic_ns()
        error=None
        try: yield
        except Exception as exc:
            error=type(exc).__name__
            raise
        finally:
            elapsed=(monotonic_ns()-start)/1e6
            m=self.metrics.setdefault(engine,{"count":0,"mean_ms":0,"max_ms":0,"min_ms":float("inf"),"errors":0})
            m["count"]+=1
            m["mean_ms"]+=(elapsed-m["mean_ms"])/m["count"]
            m["max_ms"]=max(m["max_ms"],elapsed)
            m["min_ms"]=min(m["min_ms"],elapsed)
            m["errors"]+=int(error is not None)
            m.update(last_ms=elapsed,point=point,tracking_id=tracking_id)
            if error or point!="PLC.POLL":
                self.events.append({"engine":engine,"point":point,"tracking_id":tracking_id,"ms":elapsed,"error":error})
    def snapshot(self):
        return {"metrics":{k:dict(v) for k,v in self.metrics.items()},"events":list(self.events)}
