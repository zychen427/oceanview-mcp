"""End-to-end validation against ONLY a single running OceanView simulator."""
import asyncio
import csv
import json
import math
import sys
import os
from pathlib import Path
from mcp import Client, StdioServerParameters




def rows(manifest):
    with Path(manifest["csv"]).open(encoding="utf8",newline="") as f:
        return list(csv.DictReader(f))


async def main():
    env = {key: os.environ[key] for key in ("OV_JDK", "JAVA_HOME", "OV_HOME", "ProgramFiles") if key in os.environ}
    transport = StdioServerParameters(command=sys.executable, args=["-X","utf8",str(Path(__file__).resolve().with_name("server.py"))], env=env)
    async with Client(transport,read_timeout_seconds=60) as c:
        tools=(await c.list_tools()).tools
        print("tools",len(tools),[t.name for t in tools],flush=True)
        async def run(name,**kw):
            r=await c.call_tool("oceanview_"+name,kw)
            if r.is_error:
                raise ValueError(str(r.content)[:700])
            return r.structured_content
        state=await run("status")
        if not state["simulated"] or len(state["devices"])!=1 or len(state["nodes"])!=1 or state["nodes"][0]["state"]!="FREE_RUNNING":
            raise RuntimeError("Requires one running simulator")
        sid=state["nodes"][0]["source_id"]
        async def live(name,**kw):
            return await run(name,source_id=sid,**kw)
        before=(await live("settings"))["settings"]
        print("before",before,flush=True)
        if before!=dict(integration_ms=100,scans=1,boxcar=0,shutter_open=True):
            raise RuntimeError("Initial settings changed, stopping integration test")
        try:
            result=await live("configure",integration_ms=75,scans=2,boxcar=1,shutter_open=False)
            assert result["frame_verified"] and result["settings"]["integration_ms"]==75
        finally:
            result=await live("configure",**before)
            assert result["frame_verified"] and result["settings"]==before
        print("settings verified & restored",flush=True)
        async def capture(role):
            d=await live("capture",role=role,label="v0.2 integration test",optical_path_ready=role=="reference")
            print(role,d["timestamp_ms"],d["metadata"]["shutterOpened"],d["record_id"],flush=True)
            assert d["role"]==role and d["simulated"] and len(rows(d))==2048
            return d
        dark=await capture("dark")
        assert dark["metadata"]["shutterOpened"]=="false"
        assert (await live("settings"))["settings"]==before
        ref=await capture("reference")
        sample=await capture("sample")
        assert (await run("records",limit=1))["records"][0]["record_id"]==sample["record_id"]
        result=await run("optics",sample_id=sample["record_id"],reference_id=ref["record_id"],
                         dark_id=dark["record_id"],min_reference_counts=100,wavelengths_nm=[580])
        data=rows(result)
        assert result["readings"][0]["absorbance"]==float(data[1024]["absorbance"])
        assert len(data)==2048
        for row in data:
            s,d,r=map(float,(row["sample"],row["dark"],row["reference"]))
            assert float(row["net_counts"])==s-d
            if r-d>100:
                assert math.isclose(float(row["T_percent"]),100*(s-d)/(r-d),abs_tol=1e-10)
                if s>d:
                    assert math.isclose(float(row["absorbance"]),math.log10((r-d)/(s-d)),abs_tol=1e-12)
                else:
                    assert not row["absorbance"]
            else:
                assert not row["T_percent"] and not row["absorbance"]
        print("optics",result,flush=True)
        checked=await run("analyze",record_id=sample["record_id"],wavelengths_nm=[580.0],
                          bands_nm=[[550.0,610.0]],top_peaks=3,min_prominence=2000.0,full_scale_counts=65535)
        assert checked["samples"][0]["value"]==float(rows(sample)[1024]["y"])
        assert len(checked["peaks"]) and checked["bands"][0]["area"]>0
        print("analysis",checked["samples"],checked["peaks"][0],flush=True)
        job=await live("series_start",count=3,interval_s=3.0,wavelengths_nm=[580],label="simulation test")
        for _ in range(30):
            await asyncio.sleep(0.5)
            state=await run("series_status")
            if state["state"]!="running":
                break
        print("series",state,flush=True)
        assert state["state"]=="completed" and state["saved"]==3
        trace=rows(state)
        ids=[r["record_id"] for r in trace]
        assert len(set(r["frame_ms"] for r in trace))==3
        assert state["max_abs_timing_error_s"]==max(abs(float(r["timing_error_s"])) for r in trace)
        avg=await run("average",record_ids=ids)
        a=rows(avg)
        assert len(a)==2048
        assert math.isclose(float(a[1024]["mean_counts"]),sum(float(r["580.0_nm_counts"]) for r in trace)/3)
        print("average",avg["csv"],flush=True)
        job=await live("series_start",count=4,interval_s=30)
        await asyncio.sleep(0.4)
        result=await run("series_stop",job_id=job["job_id"])
        assert result["state"]=="cancelled" and result["saved"]==1
        assert (await live("settings"))["settings"]==before
        assert (await run("status"))["nodes"][0]["state"]=="FREE_RUNNING"
        print("cancel OK, configuration restored, PASS",flush=True)


if __name__=="__main__":
    asyncio.run(main())
