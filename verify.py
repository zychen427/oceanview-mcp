"""MCP client test. Pass --exercise-simulator for reversible simulated controls and one export."""
import asyncio
import csv
import hashlib
import json
import sys
import os
from pathlib import Path
from mcp import Client, StdioServerParameters
from spectrum import summarize




async def main():
    env = {key: os.environ[key] for key in ("OV_JDK", "JAVA_HOME", "OV_HOME", "ProgramFiles") if key in os.environ}
    transport = StdioServerParameters(command=sys.executable, args=["-X","utf8",str(Path(__file__).resolve().with_name("server.py"))], env=env)
    async with Client(transport,read_timeout_seconds=35) as client:
        tools = (await client.list_tools()).tools
        print("tools", [t.name for t in tools], flush=True)
        assert {t.name for t in tools} >= {"oceanview_"+k for k in ("status","spectrum","control","export")}

        async def call(name,**params):
            res = await client.call_tool("oceanview_"+name,params)
            if res.is_error:
                raise RuntimeError(res.content)
            return res.structured_content

        original = await call("status")
        print("status",original,flush=True)
        if len(original["nodes"])!=1:
            return
        node = original["nodes"][0]
        sid = node["source_id"]
        async def snap():
            d = await call("spectrum",source_id=sid,limit=3)
            print(d["nodes"][0]["state"],d.get("timestamp_ms"),d["xy_sha256"][:16],d["summary"],flush=True)
            return d
        await snap()
        invalid = await client.call_tool("oceanview_spectrum",{"source_id":sid,"limit":999})
        assert invalid.is_error
        if "--exercise-simulator" not in sys.argv:
            return
        if not original["simulated"] or len(original["devices"])!=1:
            raise RuntimeError("Simulator required")
        running = node["state"]=="FREE_RUNNING"
        assert running or node["state"]=="PAUSED"
        async def control(op):
            result = await call("control",source_id=sid,action=op)
            print(op, result["after"]["nodes"],flush=True)
        try:
            if running:
                await control("pause")
            a,b = await snap(),await snap()
            assert a["timestamp_ms"]==b["timestamp_ms"] and a["xy_sha256"]==b["xy_sha256"]
            await control("step")
            c = await snap()
            assert c["timestamp_ms"]>a["timestamp_ms"]
            saved = await call("export",source_id=sid)
            assert saved["simulated"] and saved["xy_sha256"]==c["xy_sha256"]
            assert json.loads(Path(saved["sidecar"]).read_text(encoding="utf-8"))==saved
            raw = Path(saved["csv"]).read_bytes()
            assert hashlib.sha256(raw).hexdigest()==saved["csv_sha256"]
            rows = list(csv.reader(raw.decode().splitlines()))
            assert rows.pop(0)==["x","y"]
            x,y = [list(map(float,col)) for col in zip(*rows,strict=True)]
            assert summarize(x,y)==saved["summary"]
            assert hashlib.sha256(json.dumps([x,y],separators=(",",":")).encode()).hexdigest()==saved["xy_sha256"]
            print("export OK",saved["csv"],flush=True)
        finally:
            if running:
                state=await call("status")
                if state["pid"]==original["pid"] and state["nodes"][0]["state"]=="PAUSED":
                    await control("play")
        if running:
            d = await snap()
            await asyncio.sleep(0.35)
            e = await snap()
            assert e["timestamp_ms"]>d["timestamp_ms"]
        print("PASS",flush=True)


if __name__ == "__main__":
    asyncio.run(main())
