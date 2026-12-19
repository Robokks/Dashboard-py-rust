from queue import Queue
from threading import Lock
from desktop.operator.barcode import BarcodeReader,SAMPLE_BARCODE
from types import SimpleNamespace
import time

def reader():
    settings=SimpleNamespace(value={"barcode":{"port":"","baud":9600}})
    r=BarcodeReader(settings)
    r.close()
    return r

def test_sample_idle_scan_never_reaches_production_queue():
    r=reader()
    for _ in SAMPLE_BARCODE:r.receive_byte()
    r.receive_frame(SAMPLE_BARCODE.encode(),None)
    s=r.snapshot()
    assert s["last_idle_scan"]==SAMPLE_BARCODE
    assert s["rx_bytes"]==12 and s["scan_count"]==s["idle_scan_count"]==1
    assert s["last_idle_scan_at"] and r.take() is None

def test_production_generation_and_invalid_frame():
    r=reader()
    r.generation="request1"
    r.receive_frame(b"STALE",None)
    assert r.take() is None
    r.receive_frame(b"PRODUCTION","request1")
    assert r.take()==("request1","PRODUCTION")
    assert r.snapshot()["last_idle_scan"] is None
    r.generation=None
    r.receive_frame(b"\xff",None)
    r.receive_frame(b"ABC\x00DEF",None)
    assert r.snapshot()["invalid_frames"]==2
    assert r.take() is None

def test_real_reader_loop_with_mock_serial(monkeypatch):
    import serial
    class MockPort:
        def __init__(self,*args,**kwargs):
            self.data=iter(b"123456789012\r\n")
            self.kwargs=kwargs
        def open(self):
            assert self.port=="COM99"
            assert self.dtr is True and self.rts is True
            assert self.kwargs["port"] is None and not self.kwargs["rtscts"] and not self.kwargs["dsrdtr"]
        def read(self,n):
            try:return bytes([next(self.data)])
            except StopIteration:time.sleep(.01);return b""
        def reset_input_buffer(self):pass
        def close(self):pass
    monkeypatch.setattr(serial,"Serial",MockPort)
    settings=SimpleNamespace(value={"barcode":{"port":"COM99","baud":9600,"scanner_enabled":True}})
    r=BarcodeReader(settings)
    try:
        for _ in range(100):
            if r.snapshot()["idle_scan_count"]:break
            time.sleep(.01)
        s=r.snapshot()
        assert s["connected"] and s["port"]=="COM99"
        assert s["dtr_applied"] is True and s["rts_applied"] is True
        assert s["last_idle_scan"]==SAMPLE_BARCODE and s["idle_scan_count"]==1
        assert r.take() is None
    finally:r.close()

def test_line_settings_reopen_port(monkeypatch):
    import serial
    opened=[]
    class MockPort:
        def __init__(self,**kwargs):
            self.kwargs=kwargs
        def open(self):
            opened.append((self.port,self.dtr,self.rts,self.kwargs["rtscts"],self.kwargs["dsrdtr"]))
        def read(self,n):
            time.sleep(.005);return b""
        def close(self):pass
        def reset_input_buffer(self):pass
    monkeypatch.setattr(serial,"Serial",MockPort)
    settings=SimpleNamespace(value={"barcode":{"port":"COM12","baud":9600}})
    r=BarcodeReader(settings)
    def until(check):
        for _ in range(200):
            if check():return
            time.sleep(.01)
        raise AssertionError(r.snapshot())
    try:
        until(lambda:r.snapshot()["dtr_applied"] is True)
        assert opened[-1]==("COM12",True,True,False,False)
        settings.value={"barcode":{**settings.value["barcode"],"dtr":False,"rts":False}}
        until(lambda:r.snapshot()["connected"] and r.snapshot()["rts_applied"] is False)
        assert opened[-1]==("COM12",False,False,False,False)
        settings.value={"barcode":{**settings.value["barcode"],"rts":True}}
        until(lambda:r.snapshot()["rts_applied"] is True)
        assert opened[-1]==("COM12",False,True,False,False)
    finally:r.close()
    assert r.snapshot()["dtr_applied"] is None and r.snapshot()["rts_applied"] is None

def test_gap_framing_idle_scan_and_production_queue(monkeypatch):
    import serial
    from threading import Event
    release=Event()
    class MockPort:
        def __init__(self,**kwargs):
            self.data=iter(SAMPLE_BARCODE.encode())
        def open(self):pass
        def read(self,n):
            if release.is_set():
                try:return bytes([next(self.data)])
                except StopIteration:pass
            time.sleep(.01);return b""
        def reset_input_buffer(self):pass
        def close(self):pass
    monkeypatch.setattr(serial,"Serial",MockPort)
    r=BarcodeReader(SimpleNamespace(value={"barcode":{"port":"COM6","baud":9600}}))
    try:
        release.set()
        for _ in range(150):
            if r.snapshot()["idle_scan_count"]:break
            time.sleep(.01)
        s=r.snapshot()
        assert s["last_idle_scan"]==SAMPLE_BARCODE
        assert s["last_idle_framing"]=="Idle gap (no CR/LF)"
        assert s["raw_idle_ascii"]==SAMPLE_BARCODE
        assert s["raw_idle_hex"]==SAMPLE_BARCODE.encode().hex(" ").upper()
        assert r.take() is None
        r.generation="request"
        r.receive_frame(SAMPLE_BARCODE.encode(),"request","Idle gap (no CR/LF)")
        assert r.take()==("request",SAMPLE_BARCODE)
        assert r.snapshot()["last_production_framing"]=="Idle gap (no CR/LF)"
        r.receive_frame(SAMPLE_BARCODE.encode(),"request","CR/LF")
        assert r.take()==("request",SAMPLE_BARCODE)
    finally:r.close()

def test_raw_preview_is_bounded_and_escaped():
    r=reader()
    for _ in range(130):r.receive_byte(b"A",idle=True)
    r.receive_byte(b"\r",idle=True);r.receive_byte(b"\x00",idle=True)
    s=r.snapshot()
    assert s["rx_bytes"]==132
    assert len(s["raw_idle_hex"].split())==128
    assert s["raw_idle_ascii"].endswith("\\r\\x00")
    r.clear_raw()
    assert r.snapshot()["raw_idle_hex"]==""


def test_worker_queues_delimiterless_and_terminated_scans_only_for_active_request(monkeypatch):
    import serial
    from queue import Empty,Queue
    incoming=Queue()
    class MockPort:
        def __init__(self,**kwargs):pass
        def open(self):pass
        def read(self,n):
            try:return incoming.get(timeout=.02)
            except Empty:return b""
        def reset_input_buffer(self):
            while True:
                try:incoming.get_nowait()
                except Empty:return
        def close(self):pass
    monkeypatch.setattr(serial,"Serial",MockPort)
    r=BarcodeReader(SimpleNamespace(value={"barcode":{"port":"COM6","baud":9600}}))
    def until(check):
        for _ in range(250):
            if check():return
            time.sleep(.01)
        raise AssertionError(r.snapshot())
    def feed(data):
        for c in data:incoming.put(bytes([c]))
    try:
        until(lambda:r.snapshot()["connected"])
        feed(b"IDLE123")
        until(lambda:r.snapshot()["idle_scan_count"]==1)
        assert r.take() is None
        r.generation="order-1"
        until(lambda:r.snapshot()["armed_generation"]=="order-1")
        feed(b"SERIAL123")
        until(lambda:r.snapshot()["production_scan_count"]==1)
        until(lambda:not r.events.empty())
        assert r.take()==("order-1","SERIAL123")
        feed(b"SERIAL456\r\n")
        until(lambda:not r.events.empty())
        assert r.take()==("order-1","SERIAL456")
        assert r.take() is None
        r.generation=None
        until(lambda:r.snapshot()["armed_generation"] is None)
        feed(b"AFTER789")
        until(lambda:r.snapshot()["idle_scan_count"]==2)
        assert r.take() is None
    finally:r.close()
