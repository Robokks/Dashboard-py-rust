"""Single-owner development IPC; gRPC is default and JSONL is explicit diagnostic mode."""
import asyncio,json,os,subprocess

def child_options():
    return {"creationflags":subprocess.CREATE_NO_WINDOW} if os.name=="nt" else {}
class JsonLineTransport:
    async def start(self,binary):
        self.process=await asyncio.create_subprocess_exec(str(binary),stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,**child_options())
        self.lock=asyncio.Lock()
        self.broken=False
    async def exchange(self,action):
        async with self.lock:
            if self.broken:raise RuntimeError("Transport needs restart")
            try:
                self.process.stdin.write((json.dumps(action)+"\n").encode())
                await self.process.stdin.drain()
                line=await asyncio.wait_for(self.process.stdout.readline(),2)
                if not line:raise RuntimeError("Simulator exited")
                result=json.loads(line)
            except BaseException:
                self.broken=True
                raise
            if "error" in result:raise ValueError(result["error"])
            return result["snapshot"]
    async def close(self):
        if self.process.stdin:
            try:self.process.stdin.close()
            except (OSError,RuntimeError):pass
        try:await asyncio.wait_for(self.process.wait(),2)
        except asyncio.TimeoutError:
            if self.process.returncode is None:self.process.kill()
            await self.process.wait()

class GrpcTransport:
    async def start(self,binary):
        import os,secrets
        import grpc
        from google.protobuf import descriptor_pb2,descriptor_pool,message_factory
        # Same wire schema as core/proto/dashboard.proto. Build a private descriptor
        # rather than requiring a protoc executable on installed Windows machines.
        schema=descriptor_pb2.FileDescriptorProto(name="dashboard.proto",package="dashboard.v1",syntax="proto3")
        msg=schema.message_type.add(name="Envelope")
        msg.field.add(name="payload",number=1,label=1,type=12)
        pool=descriptor_pool.DescriptorPool()
        pool.Add(schema)
        self.envelope=message_factory.GetMessageClass(pool.FindMessageTypeByName("dashboard.v1.Envelope"))
        self.lock=asyncio.Lock();self.broken=True
        self.token=secrets.token_hex(32);self.channel=None
        self.process=await asyncio.create_subprocess_exec(str(binary),"--grpc",stdout=asyncio.subprocess.PIPE,
            env={**os.environ,"DASHBOARD_IPC_TOKEN":self.token},**child_options())
        try:
            line=await asyncio.wait_for(self.process.stdout.readline(),10)
            if not line.startswith(b"GRPC_PORT="):raise RuntimeError("Invalid core startup response")
            port=int(line.strip().split(b"=",1)[1])
            if not 1<=port<=65535:raise RuntimeError("Invalid IPC port")
            self.channel=grpc.aio.insecure_channel(f"127.0.0.1:{port}",options=[
                ("grpc.max_receive_message_length",1048576),("grpc.max_send_message_length",65536),
                ("grpc.enable_retries",0)])
            await asyncio.wait_for(self.channel.channel_ready(),5)
            self.rpc=self.channel.unary_unary("/dashboard.v1.DashboardCore/Exchange",
                request_serializer=lambda msg:msg.SerializeToString(),response_deserializer=self.envelope.FromString)
            self.broken=False
        except BaseException:
            await self.close()
            raise

    async def exchange(self,action):
        async with self.lock:
            if self.broken:raise RuntimeError("Transport needs restart")
            try:
                req=self.envelope(payload=json.dumps(action,allow_nan=False).encode())
                reply=await self.rpc(req,metadata=(("authorization",self.token),),timeout=2)
                result=json.loads(reply.payload)
                if not isinstance(result,dict) or ("error" not in result and "snapshot" not in result):
                    raise RuntimeError("Invalid IPC response")
            except BaseException:
                self.broken=True
                raise
            if "error" in result:raise ValueError(result["error"])
            return result["snapshot"]

    async def close(self):
        self.broken=True
        if self.channel is not None:await self.channel.close()
        if self.process.returncode is None:
            try:self.process.terminate()
            except ProcessLookupError:pass
        try:await asyncio.wait_for(self.process.wait(),2)
        except asyncio.TimeoutError:
            if self.process.returncode is None:self.process.kill()
            await self.process.wait()

class Transport:
    def __init__(self):
        import os
        self.mode=os.getenv("DASHBOARD_IPC","grpc")
        if self.mode not in ("grpc","jsonl"):raise ValueError("Unsupported IPC mode")
        self.adapter=GrpcTransport() if self.mode=="grpc" else JsonLineTransport()

    @property
    def broken(self):return self.adapter.broken

    @property
    def process(self):return self.adapter.process

    async def start(self,binary):await self.adapter.start(binary)
    async def exchange(self,action):return await self.adapter.exchange(action)
    async def close(self):await self.adapter.close()
