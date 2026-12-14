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
        assert s["last_idle_scan"]==SAMPLE_BARCODE and s["idle_scan_count"]==1
        assert r.take() is None
    finally:r.close()
