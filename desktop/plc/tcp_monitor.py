"""Bounded application-level SLMP stream trace; no socket I/O or disk logging."""
from collections import deque
from datetime import datetime,timezone
from time import monotonic

class TCPMonitor:
    def __init__(self):
        self.events=deque(maxlen=200)
        self.sequence=0
        self.until=0.0
        self.tx_bytes=self.rx_bytes=self.tx_frames=self.rx_frames=self.errors=0
        self.last_response_ms=None
    @property
    def capturing(self):return monotonic()<self.until
    def start(self):
        self.events.clear();self.until=monotonic()+300
    def stop(self):self.until=0.0
    def clear(self):self.events.clear()
    def record(self,direction,data=b"",*,message="",transaction=None,end_code=None,elapsed_ms=None):
        if direction=="TX":
            self.tx_bytes+=len(data);self.tx_frames+=1
        elif direction=="RX":
            self.rx_bytes+=len(data);self.rx_frames+=1
            self.last_response_ms=elapsed_ms
        elif direction=="ERROR":self.errors+=1
        if not self.capturing:return
        self.sequence+=1
        self.events.append({"id":self.sequence,"timestamp":datetime.now(timezone.utc).isoformat(),
            "direction":direction,"length":len(data),"hex":data[:4105].hex(" ").upper(),
            "message":message,"transaction":transaction,"end_code":end_code,
            "elapsed_ms":elapsed_ms})
    def snapshot(self,after=0):
        events=[e for e in self.events if e["id"]>after][:50]
        return {"capturing":self.capturing,"remaining_s":max(0,int(self.until-monotonic())),
            "events":events,"cursor":events[-1]["id"] if events else max(after,self.sequence),
            "dropped":max(0,self.events[0]["id"]-after-1) if self.events and after else 0,
            "tx_bytes":self.tx_bytes,"rx_bytes":self.rx_bytes,"tx_frames":self.tx_frames,
            "rx_frames":self.rx_frames,"errors":self.errors,"last_response_ms":self.last_response_ms}
