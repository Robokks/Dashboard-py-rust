"""Serial barcode reader with passive idle diagnostics and request-scoped queue."""
from datetime import datetime, timezone
from queue import Queue, Full, Empty
from threading import Event, Thread, Lock
from time import monotonic
from collections import deque

SAMPLE_BARCODE="123456789012"
DIAGNOSTIC_GAP_SECONDS=.25

class BarcodeReader:
    def __init__(self,settings):
        self.settings=settings;self.events=Queue(64);self.stop_event=Event()
        self.lock=Lock()
        self.raw_idle=deque(maxlen=128)
        self.status={"connected":False,"error":None,"dropped":0,"enabled":True,
                     "port":None,"baud":None,"parity":None,"stopbits":None,"bytesize":None,
                     "dtr":True,"rts":True,"dtr_applied":None,"rts_applied":None,
                     "rx_bytes":0,"scan_count":0,"idle_scan_count":0,"invalid_frames":0,
                     "last_rx_at":None,"last_scan_at":None,"last_idle_scan":None,"last_idle_scan_at":None,
                     "last_idle_framing":None}
        self.generation=None
        self.worker=Thread(target=self.run,daemon=True,name="Barcode COM");self.worker.start()
    def update(self,**kwargs):
        with self.lock:self.status.update(kwargs)
    def snapshot(self):
        with self.lock:
            raw=bytes(self.raw_idle)
            return {**self.status,"raw_idle_hex":raw.hex(" ").upper(),
                    "raw_idle_ascii":"".join(chr(v) if 32<=v<=126 else "\\r" if v==13 else "\\n" if v==10 else "\\x%02X"%v for v in raw)}
    def increment(self,key):
        with self.lock:self.status[key]+=1
    def receive_byte(self,data=None,idle=False):
        with self.lock:
            self.status["rx_bytes"]+=len(data) if data else 1
            self.status["last_rx_at"]=datetime.now(timezone.utc).isoformat()
            if idle and data:self.raw_idle.extend(data)
    def clear_raw(self):
        with self.lock:self.raw_idle.clear()
    def receive_frame(self,buf,generation,framing="CR/LF"):
        # Timeout framing is a diagnostic observation only.
        if framing!="CR/LF" and generation is not None:return
        try:value=bytes(buf).decode("utf8").strip()
        except UnicodeError:
            self.increment("invalid_frames");self.update(error="Invalid scanner encoding");return
        if not value:return
        if any(ord(c)<32 or ord(c)==127 for c in value):
            self.increment("invalid_frames");self.update(error="Invalid barcode control character");return
        if generation!=self.generation:return
        now=datetime.now(timezone.utc).isoformat()
        with self.lock:
            self.status["scan_count"]+=1;self.status["last_scan_at"]=now;self.status["error"]=None
            if generation is None:
                self.status["idle_scan_count"]+=1
                self.status["last_idle_scan"]=value;self.status["last_idle_scan_at"]=now
                self.status["last_idle_framing"]=framing
        # Idle test scans never enter the production queue.
        if generation is not None and generation==self.generation:
            try:self.events.put_nowait((generation,value))
            except Full:self.increment("dropped")
    def run(self):
        import serial
        port=None;signature=None;buf=bytearray();generation=None;discard=False;last_byte=None
        try:
            while not self.stop_event.is_set():
                c=self.settings.value["barcode"]
                enabled=c.get("scanner_enabled",True)
                desired=(c["port"] if enabled else "",c["baud"],c.get("parity","N"),c.get("stopbits",1),c.get("bytesize",8),c.get("dtr",True),c.get("rts",True))
                try:
                    if signature!=desired:
                        if port:port.close()
                        port=None;signature=desired;buf.clear();discard=False;last_byte=None;self.clear_raw()
                        self.update(connected=False,error=None,last_idle_scan=None,last_idle_scan_at=None,last_idle_framing=None,
                                    port=desired[0] or None,baud=desired[1],parity=desired[2],stopbits=desired[3],bytesize=desired[4],
                                    dtr=desired[5],rts=desired[6],dtr_applied=None,rts_applied=None)
                    self.update(enabled=enabled)
                    if not desired[0]:
                        self.update(connected=False,error=None)
                        self.stop_event.wait(.25);continue
                    if port is None:
                        # Set static line states before opening, including on reconnect.
                        # Do not enable RTS/CTS or DSR/DTR flow control: these
                        # options explicitly assert the output signals.
                        port=serial.Serial(port=None,baudrate=desired[1],parity=desired[2],
                                           stopbits=desired[3],bytesize=desired[4],timeout=.1,
                                           rtscts=False,dsrdtr=False,xonxoff=False)
                        port.dtr=desired[5];port.rts=desired[6]
                        port.port=desired[0];port.open()
                        self.update(connected=True,error=None,dtr_applied=bool(port.dtr),rts_applied=bool(port.rts))
                    if generation!=self.generation:
                        generation=self.generation;buf.clear();discard=False;last_byte=None;self.clear_raw();port.reset_input_buffer()
                    data=port.read(1)
                    now=monotonic()
                    if generation!=self.generation:
                        if data:self.receive_byte(data)
                        buf.clear();discard=True;last_byte=None;continue
                    if generation is None and last_byte is not None and now-last_byte>=DIAGNOSTIC_GAP_SECONDS:
                        if buf and not discard:self.receive_frame(buf,None,"Idle gap (no CR/LF)")
                        # Recover even after a long or malformed diagnostic burst.
                        buf.clear();discard=False;last_byte=None
                    if not data:continue
                    self.receive_byte(data,idle=generation is None)
                    last_byte=now
                    if data in (b"\r",b"\n"):
                        if buf and not discard:self.receive_frame(buf,generation)
                        buf.clear();discard=False;last_byte=None
                    elif discard:continue
                    elif len(buf)<256:buf.extend(data)
                    else:
                        buf.clear();discard=True
                        self.increment("invalid_frames");self.update(error="Barcode frame too long")
                except (OSError,ValueError,serial.SerialException) as exc:
                    self.update(connected=False,dtr_applied=None,rts_applied=None,error=type(exc).__name__+": "+str(exc)[:160])
                    if port:
                        try:port.close()
                        except OSError:pass
                    port=None;buf.clear();discard=False;last_byte=None;self.stop_event.wait(1)
        finally:
            if port:port.close()
            self.update(connected=False,dtr_applied=None,rts_applied=None)
    def take(self):
        try:return self.events.get_nowait()
        except Empty:return None
    def close(self):
        self.stop_event.set();self.worker.join(3)
