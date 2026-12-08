"""Serial barcode reader with bounded queue and request-scoped scan assembly."""
from queue import Queue, Full, Empty
from threading import Event, Thread
from time import monotonic
class BarcodeReader:
    def __init__(self,settings):
        self.settings=settings;self.events=Queue(64);self.stop_event=Event()
        self.status={"connected":False,"error":None,"dropped":0}
        self.generation=None
        self.worker=Thread(target=self.run,daemon=True,name="Barcode COM");self.worker.start()
    def run(self):
        import serial
        port=None;signature=None;buf=bytearray();generation=None
        try:
            while not self.stop_event.is_set():
                c=self.settings.value["barcode"]
                desired=(c["port"] if c.get("scanner_enabled",True) else "",c["baud"],c.get("parity","N"),c.get("stopbits",1),c.get("bytesize",8))
                try:
                    if signature!=desired:
                        if port:port.close()
                        port=None;signature=desired;buf.clear()
                    if not desired[0]:
                        self.status.update(connected=False,error=None)
                        self.stop_event.wait(.25);continue
                    if port is None:
                        port=serial.Serial(desired[0],desired[1],parity=desired[2],stopbits=desired[3],bytesize=desired[4],timeout=.1)
                        self.status.update(connected=True,error=None)
                    if generation!=self.generation:
                        generation=self.generation;buf.clear();port.reset_input_buffer()
                    data=port.read(1)
                    if not data:continue
                    if data in (b"\r",b"\n"):
                        if buf and generation is not None and generation==self.generation:
                            try:self.events.put_nowait((generation,bytes(buf).decode("utf8").strip()))
                            except Full:self.status["dropped"]+=1
                            except UnicodeError:self.status["error"]="Invalid scanner encoding"
                        buf.clear()
                    elif len(buf)<256:buf.extend(data)
                    else:buf.clear();self.status["error"]="Barcode frame too long";port.reset_input_buffer()
                except (OSError,ValueError,serial.SerialException) as exc:
                    self.status.update(connected=False,error=type(exc).__name__)
                    if port:
                        try:port.close()
                        except OSError:pass
                    port=None;buf.clear();self.stop_event.wait(1)
        finally:
            if port:port.close()
    def take(self):
        try:return self.events.get_nowait()
        except Empty:return None
    def close(self):
        self.stop_event.set();self.worker.join(3)
