"""Standalone loopback-only Mitsubishi-compatible binary 3E D/M test server."""
import json, socketserver, struct, threading, time
from collections import deque
from desktop.slmp import ROUTE
from desktop.sim_plc import SimPLC, CONTROL, FLAGS
from desktop.plc_blocks import BlockPlan, WIDTHS, address
from desktop.plc_transactions import encode, split_address
from desktop.plc.digital_acquisition import BIT_DEVICES, format_device_address

class Memory:
    def __init__(self,mapping):
        self.plc=SimPLC(mapping)
        self.lock=threading.RLock()
        self.words={};self.online=True;self.delay_ms=0;self.fail_next=0
        self.reads=0;self.writes=0;self.errors=0;self.trace=deque(maxlen=200)
        self.controls={};self.fields={}
        self.last_tick=time.monotonic()
        for i in range(200):self.words["D",1600+i]=0
        for i in range(50):self.words["D",1500+i]=65535
        for name,(index,kind) in CONTROL.items():
            self.controls[name]={"address":f"D{1600+index}","type":kind,"count":1,"word_order":"low_first"}
        for field in self.plc.plan.telegram.fields:
            self.fields["Telegram",field.name]={"address":f"D{address(self.plc.plan.telegram.start)+field.offset}","type":field.kind,"count":field.count,"word_order":field.word_order}
        for channel in self.plc.plan.digital.channels:
            self.fields[channel.group,channel.name]={"address":channel.address,"type":"boolean","count":1,"digital":channel}
        for group,name,source,addr,start,width,order,kind,plan in self.plc.plan.analog.channels:
            self.fields[group,name]={"address":addr,"type":kind,"count":1,"word_order":order}
        for row in mapping["rows"]:
            if row["sheet"] in ("DI","DO","AI","AO","Telegram","Fault"):continue
            self.fields[row["sheet"],row["name"]]={**row,"word_order":"low_first","encoding":"ascii","byte_order":"low_first"}
        self.ack_field=next((r for r in mapping["rows"] if r["sheet"]=="PCWrite" and (r["source"] or r["name"])=="pc_ack"),None)
        self._control("connected",1)
        self._control("machine_mode",0)
    def read(self,device,start,count):
        return tuple(self.words.get((device,start+i),False if device in BIT_DEVICES else 0) for i in range(count))
    def put(self,device,start,payload):
        self.words.update({(device,start+i):v for i,v in enumerate(payload)})
    def _control(self,name,value):
        field=self.controls[name]
        self.put("D",address(field["address"]),encode(field,value))
    def control(self,name):
        f=self.controls[name];start=address(f["address"])
        return sum(v<<(16*i) for i,v in enumerate(self.read("D",start,WIDTHS[f["type"]])))
    def tick(self):
        with self.lock:
            now=time.monotonic();dt=int((now-self.last_tick)*1000);self.last_tick=now
            self._control("heartbeat",(self.control("heartbeat")+1)%1001)
            self._control("revision",(self.control("revision")+1)%(1<<64))
            if self.control("sequence_on"):
                for name in ("elapsed_ms","rig_runtime_ms","cycle_time_ms"):
                    self._control(name,self.control(name)+max(0,dt))
    def machine(self,on):
        with self.lock:
            if on and any(x!=65535 for x in self.read("D",1500,50)):raise ValueError("Clear faults before starting")
            self._control("sequence_on",int(on))
            self._control("bench_status",2 if any(x!=65535 for x in self.read("D",1500,50)) else int(on))
            self._control("step",2 if on else 0)
            if on:self._control("elapsed_ms",0);self._control("cycle_time_ms",0)
            else:
                for name in ("pc_command","popup_id","interlock_id"):self._control(name,0)
    def request(self,cmd):
        with self.lock:
            if cmd not in (1,2,6) or not self.control("sequence_on") or self.control("bench_status")==2 or self.control("pc_command"):
                raise ValueError("Start a fault-free sequence and finish the previous request")
            self._control("request_id",self.control("request_id")+1)
            self._control("pc_ack",0);self._control("pc_command",cmd)
    def fault(self,index,code):
        if not 0<=index<50 or not -1<=code<=32767:raise ValueError("Fault index 0–49; ID -1–32767")
        with self.lock:
            self.put("D",1500+index,(code&65535,))
            active=any(x!=65535 for x in self.read("D",1500,50))
            self._control("bench_status",2 if active else int(bool(self.control("sequence_on"))))
            if active:self._control("pc_command",0);self._control("popup_id",0)
    def edit(self,group,name,value):
        with self.lock:
            field=self.fields[group,name]
            if group not in ("Telegram","DI","DO","AI","AO","Report"):raise ValueError("PC-write fields are monitor only")
            if group=="Telegram" and name in {"sequence_on","bench_status","pc_command","request_id","pc_ack","revision","heartbeat","connected"}:
                raise ValueError("Use sequence, request and communication controls")
            if "digital" in field:
                c=field["digital"]
                if type(value) is not bool:raise ValueError("Enter true or false")
                if c.bit is None:self.put(c.device,c.point,(value if c.device in BIT_DEVICES else int(value),))
                else:
                    raw=self.read("D",c.point,1)[0];self.put("D",c.point,((raw | (1<<c.bit)) if value else (raw & ~(1<<c.bit)),))
            else:
                dev,start=split_address(field["address"]);self.put(dev,start,encode(field,value))
    def value(self,field):
        if "digital" in field:
            c=field["digital"];raw=self.read(c.device,c.point,1)[0]
            return bool(raw if c.bit is None else raw & (1<<c.bit))
        dev,start=split_address(field["address"]);kind=field["type"];n=field["count"]
        if kind=="boolean":
            raw=self.read(dev,start,n);return raw[0] if n==1 else list(raw)
        if kind=="string":
            return b"".join(v.to_bytes(2,"little") for v in self.read(dev,start,(n+1)//2)).rstrip(b"\0").decode("ascii",errors="replace")
        plan=BlockPlan.compile({"start":field["address"],"count":n*WIDTHS[kind],"word_order":field["word_order"],"fields":[{"name":"v","address":field["address"],"type":kind,"count":n}]})
        return plan.decode(self.read(dev,start,plan.count))["v"]
    def snapshot(self):
        with self.lock:
            return [(g,n,f["address"],f["type"],self.value(f)) for (g,n),f in self.fields.items()]
    def process(self,body):
        with self.lock:
            if not self.online:raise ConnectionError("Offline")
            if self.fail_next:
                self.fail_next-=1;self.errors+=1;return 0xC051,b""
            if len(body)<12:return 0xC061,b""
            _,cmd,sub=struct.unpack_from("<HHH",body)
            start=int.from_bytes(body[6:9],"little");device={0xA8:"D",0x90:"M",0x9C:"X",0x9D:"Y"}.get(body[9]);count=struct.unpack_from("<H",body,10)[0]
            if not device or sub!=int(device in BIT_DEVICES) or not 1<=count<=960 or start+count>1<<24:return 0xC056,b""
            if cmd==0x0401 and len(body)==12:
                self.reads+=1;raw=self.read(device,start,count)
                payload=struct.pack(f"<{count}H",*raw) if device=="D" else bytes((int(raw[i])<<4)|(int(raw[i+1]) if i+1<count else 0) for i in range(0,count,2))
            elif cmd==0x1401:
                # Physical I/O can be edited locally for simulation, never over SLMP writes.
                if device in ("X","Y"):return 0xC056,b""
                # Never allow client writes to input Telegram/fault memory.
                if device=="D" and start<1800 and start+count>1500:return 0xC056,b""
                expected=2*count if device=="D" else (count+1)//2
                if len(body)!=12+expected:return 0xC061,b""
                if device=="D":raw=struct.unpack(f"<{count}H",body[12:])
                else:
                    bits=[n for byte in body[12:] for n in (byte>>4,byte&15)]
                    if any(v not in (0,1) for v in bits) or count%2 and bits[-1]!=0:return 0xC061,b""
                    raw=tuple(bool(v) for v in bits[:count])
                if len(self.words)+count>200000:return 0xC056,b""
                self.put(device,start,raw);self.writes+=1;payload=b""
                if self.ack_field:
                    dev,point=split_address(self.ack_field["address"])
                    if device==dev and start<=point<start+count:
                        ack=self.read(dev,point,1)[0]
                        if ack and ack==self.control("pc_command"):
                            self._control("pc_ack",ack);self._control("pc_command",0)
                            if ack==2:self._control("step",12)
                self.trace.appendleft(f"{time.strftime('%H:%M:%S')}  WRITE  {format_device_address(device,start)}[{count}]")
            else:return 0xC059,b""
            return 0,payload

class Handler(socketserver.BaseRequestHandler):
    def recv(self,n):
        data=bytearray()
        while len(data)<n:
            part=self.request.recv(n-len(data))
            if not part:raise EOFError
            data.extend(part)
        return bytes(data)
    def handle(self):
        self.request.settimeout(5)
        try:
            while True:
                h=self.recv(9)
                if h[:7]!=b"\x50\x00"+ROUTE:return
                n=struct.unpack_from("<H",h,7)[0]
                if not 12<=n<=4096:return
                body=self.recv(n)
                delay=self.server.memory.delay_ms
                if delay:time.sleep(delay/1000)
                code,payload=self.server.memory.process(body)
                self.request.sendall(b"\xD0\x00"+ROUTE+struct.pack("<HH",len(payload)+2,code)+payload)
        except (OSError,EOFError,ConnectionError):pass

class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address=True
    daemon_threads=True
    def __init__(self,port,memory):
        self.memory=memory
        super().__init__(("127.0.0.1",port),Handler)
