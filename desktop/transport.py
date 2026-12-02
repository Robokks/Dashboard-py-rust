"""Single-owner subprocess transport; no production PLC connection."""
import asyncio,json
class Transport:
    async def start(self,binary):
        self.process=await asyncio.create_subprocess_exec(str(binary),stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE)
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
        self.process.stdin.close()
        try:await asyncio.wait_for(self.process.wait(),2)
        except asyncio.TimeoutError:self.process.kill();await self.process.wait()
