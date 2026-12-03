import asyncio
import os
from pathlib import Path
import grpc
import pytest
from desktop.transport import GrpcTransport,JsonLineTransport

def test_grpc_authentication_and_legacy_equivalence():
    binary=Path("core/target/release")/("dashboard-core.exe" if os.name=="nt" else "dashboard-core")
    assert binary.exists()
    async def scenario():
        g=GrpcTransport();j=JsonLineTransport()
        await g.start(binary.resolve())
        try:
            await j.start(binary.resolve())
            try:
                with pytest.raises(grpc.aio.AioRpcError) as err:
                    await g.rpc(g.envelope(payload=b'{"action":"start"}'),timeout=2)
                assert err.value.code()==grpc.StatusCode.UNAUTHENTICATED
                for action in ({"action":"poll","dt_ms":50},{"action":"start"},{"action":"request","command":2},{"action":"ack","command":2,"request_id":1},{"action":"poll","dt_ms":50}):
                    assert await g.exchange(action)==await j.exchange(action)
                with pytest.raises(ValueError):
                    await g.exchange({"action":"start"})
                assert not g.broken
            finally:await j.close()
        finally:await g.close()
    asyncio.run(scenario())
