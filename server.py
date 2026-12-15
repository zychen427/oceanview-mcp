"""Local stdio MCP for the running OceanView 2.0.14 bundled Java process."""
import csv
import hashlib
import json
import os
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Literal, Any

import psutil
from mcp.server import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

from build import JDK, BUILD
from spectrum import summarize
import records
from optics import analyze, interpolate
from uuid import uuid4
import statistics
import math

OV = Path(os.environ.get("OV_HOME", str(Path(os.environ.get("ProgramFiles", "C:/Program Files"))/"OceanView"/"oceanview"))).resolve()
TARGET = OV / "_jvm/bin/javaw.exe"
JAVA = JDK / "bin/java.exe" if JDK else None
LOCK = threading.RLock()
Source = Annotated[int, Field(strict=True, ge=-2147483648, le=2147483647, description="source_id from oceanview_status")]
mcp = MCPServer("oceanview_mcp", version="0.2.0",
                instructions="Check status before live operations. Mark simulated data. Use record IDs for offline analysis. Use series tools for timed snapshots.")
READ = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False)


def target() -> psutil.Process:
    matches = []
    for p in psutil.process_iter(["name"]):
        try:
            if (p.info["name"] or "").lower() == "javaw.exe" and Path(p.exe()).resolve() == TARGET:
                matches.append(p)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    if len(matches) != 1:
        raise RuntimeError(f"Found {len(matches)} matching OceanView JVMs. Open one instance under {OV} in the same user session.")
    return matches[0]


def invoke(p: psutil.Process, op: str, source: int = 0) -> dict:
    if not p.is_running() or Path(p.exe()).resolve() != TARGET:
        raise RuntimeError("OceanView instance changed. Refresh status.")
    if not (BUILD / "ov-agent.jar").is_file() or JAVA is None or not JAVA.is_file():
        raise RuntimeError("Check OV_JDK and run python build.py before using OceanView MCP.")
    try:
        proc = subprocess.run([JAVA, "-cp", BUILD, "OvAttach", str(p.pid), op, str(source)],
                              capture_output=True, timeout=13, creationflags=subprocess.CREATE_NO_WINDOW)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Attach timeout. Outcome unknown. Read status before retrying.") from exc
    if proc.returncode:
        raise RuntimeError("OceanView bridge failed. Check status before retrying. " +
                           proc.stderr.decode("utf-8","replace")[:550])
    data = json.loads(proc.stdout)
    if "error" in data:
        raise RuntimeError(data["error"] + ". Refresh status before retrying.")
    data["pid"] = p.pid
    data["process_started"] = p.create_time()
    devices = data["devices"]
    data["simulated"] = bool(devices) and all(".devsim." in d["driver"] for d in devices)
    return data


def frame(p: psutil.Process, source: int) -> tuple[dict,list,list]:
    d = invoke(p,"read",source)
    a,b = d.pop("axes")
    x,y = a.pop("values"), b.pop("values")
    d.update(source_id=source, x_axis=a, y_axis=b, summary=summarize(x,y),
             retrieved_utc=datetime.now(timezone.utc).isoformat(),
             xy_sha256=hashlib.sha256(json.dumps([x,y],separators=(",",":")).encode()).hexdigest())
    return d,x,y


@mcp.tool(annotations=READ)
def oceanview_status() -> dict[str, Any]:
    """Return the open devices, simulator flag, acquisition IDs, states and data classes. No device scan."""
    with LOCK:
        return invoke(target(),"status")


@mcp.tool(annotations=READ)
def oceanview_spectrum(source_id: Source, offset: Annotated[int, Field(ge=0)] = 0,
                       limit: Annotated[int, Field(ge=0,le=256)] = 0) -> dict[str, Any]:
    """Read the latest cached spectrum and its metadata. Optional XY slice, limit 0 for summary.
    A running source can change between calls. Compare xy_sha256 and timestamp_ms, or use export.
    """
    with LOCK:
        d,x,y = frame(target(),source_id)
        if offset >= len(x):
            raise ValueError("offset is outside this spectrum")
        d.update(offset=offset, points=list(zip(x[offset:offset+limit],y[offset:offset+limit])))
        return d


@mcp.tool(annotations=WRITE)
def oceanview_export(source_id: Source, label: Annotated[str,Field(max_length=100)]="") -> dict[str, Any]:
    """Save a new full XY CSV and matching JSON with units, source, metadata and SHA-256 under exports/."""
    with LOCK:
        return records.save(frame(target(),source_id),"sample",label)


@mcp.tool(annotations=WRITE)
def oceanview_control(source_id: Source, action: Literal["pause","step","play"]) -> dict[str, Any]:
    """Change a single simulated acquisition. Pause running, step once while paused, or play paused.
    No physical hardware control. Read back state and check that step advanced the frame.
    """
    with LOCK:
        ensure_idle()
        p = target()
        before = invoke(p,"status")
        if (not before["simulated"] or len(before["devices"])!=1 or len(before["nodes"])!=1
                or before["nodes"][0]["source_id"]!=source_id):
            raise ValueError("Select the only node of a single simulator using oceanview_status.")
        desired = "FREE_RUNNING" if action=="play" else "PAUSED"
        pre = before["nodes"][0]["state"]
        if action!="step" and pre==desired:
            return dict(action=action, changed=False, after=before)
        if action=="step" and pre!="PAUSED":
            raise ValueError("Pause before single step.")
        old = frame(p,source_id)[0] if action=="step" else None
        invoke(p,action,source_id)
        for wait in (0.2,0.5,1.0):
            time.sleep(wait)
            after = frame(p,source_id)[0] if old else invoke(p,"status")
            if len(after["nodes"])!=1 or after["nodes"][0]["source_id"]!=source_id:
                break
            if after["nodes"][0]["state"]==desired:
                if old and old.get("timestamp_ms")==after.get("timestamp_ms") and old["xy_sha256"]==after["xy_sha256"]:
                    continue
                return dict(action=action, changed=True, before_state=pre, after=after)
        raise RuntimeError("Action submitted but transition unconfirmed. Inspect status and frame before retrying.")


Number=Annotated[float,Field(allow_inf_nan=False)]
Wavelengths=Annotated[list[Number],Field(max_length=32)]
Record=Annotated[str,Field(pattern="^"+records.ID+"$")]
JOB={}
STOP=threading.Event()
WORKER=None


def ensure_idle():
    if JOB.get("state") in ("running","stopping"):
        raise ValueError("Stop the current timed series before changing acquisition.")


def read_settings(p,source):
    d=invoke(p,"settings",source)
    if not d["simulated"] or len(d["nodes"])!=1 or len(d["devices"])!=1 or d["nodes"][0]["source_id"]!=source:
        raise ValueError("Settings require one simulated device and one source")
    return d


def set_settings(p,source,settings):
    ms,n,width,opened=(settings[k] for k in ("integration_ms","scans","boxcar","shutter_open"))
    if not (1<=ms<=10000 and 1<=n<=100 and 0<=width<=50 and ms*n<=10000):
        raise ValueError("Simulator limits: 1–10000 ms, 1–100 scans, 0–50 boxcar, <=10000 ms total")
    return invoke(p,f"set:{ms}:{n}:{width}:{int(opened)}",source)


def matches(d,settings):
    m=d["metadata"]
    return (math.isclose(float(m["integrationTimeSeconds"])*1000,settings["integration_ms"])
            and int(m["scansToAverage"])==settings["scans"]
            and int(m["boxcarWidth"])==settings["boxcar"]
            and m["shutterOpened"].lower()==str(settings["shutter_open"]).lower())


def confirmed_frame(p,sid,settings,previous):
    deadline=time.monotonic()+4+2*settings["integration_ms"]*settings["scans"]/1000
    while True:
        raw=frame(p,sid)
        d=raw[0]
        if not d["simulated"] or len(d["nodes"])!=1 or len(d["devices"])!=1:
            raise RuntimeError("Device or node changed")
        if d.get("timestamp_ms",0)>previous and matches(d,settings):
            return raw
        if time.monotonic()>deadline:
            raise RuntimeError("No matching fresh frame. Inspect current settings.")
        time.sleep(0.25)


@mcp.tool(annotations=READ)
def oceanview_settings(source_id: Source) -> dict[str,Any]:
    """Read the simulator's live controls, including while paused. Cached spectra can have older settings."""
    with LOCK:
        return read_settings(target(),source_id)


@mcp.tool(annotations=WRITE)
def oceanview_configure(source_id: Source,
                        integration_ms: Annotated[int,Field(strict=True,ge=1,le=10000)]|None=None,
                        scans: Annotated[int,Field(strict=True,ge=1,le=100)]|None=None,
                        boxcar: Annotated[int,Field(strict=True,ge=0,le=50)]|None=None,
                        shutter_open: Annotated[bool,Field(strict=True)]|None=None) -> dict[str,Any]:
    """Set selected simulator controls, total integration <=10 s. Verify on a new running frame.
    While paused only control readback is possible. Step before using a new spectrum.
    """
    with LOCK:
        ensure_idle()
        p=target()
        before=read_settings(p,source_id)
        changes={k:v for k,v in dict(integration_ms=integration_ms,scans=scans,boxcar=boxcar,
                                     shutter_open=shutter_open).items() if v is not None}
        if not changes:
            raise ValueError("Specify at least one change or call oceanview_settings")
        cfg={**before["settings"],**changes}
        running=before["nodes"][0]["state"]=="FREE_RUNNING"
        stamp=frame(p,source_id)[0]["timestamp_ms"] if running else None
        d=set_settings(p,source_id,cfg)
        d["frame_verified"]=False
        if running:
            try:
                new=confirmed_frame(p,source_id,cfg,stamp)[0]
            except Exception:
                if read_settings(p,source_id)["settings"]==cfg:
                    set_settings(p,source_id,before["settings"])
                raise
            d.update(frame_verified=True,timestamp_ms=new["timestamp_ms"])
        return d


@mcp.tool(annotations=WRITE)
def oceanview_capture(source_id: Source, role: Literal["dark","reference","sample"],
                      label: Annotated[str,Field(max_length=100)]="",
                      optical_path_ready: bool=False) -> dict[str,Any]:
    """Save a role-tagged current frame. Simulator dark temporarily closes and restores its shutter.
    For physical reference/dark inputs require confirmed blank/blocked path via optical_path_ready.
    Physical hardware is never actuated. Paused frames reflect the last exposure.
    """
    with LOCK:
        p=target()
        raw=frame(p,source_id)
        first=raw
        d=raw[0]
        if len(d["nodes"])!=1 or len(d["devices"])!=1:
            raise ValueError("Select one acquisition and one device for calibration")
        running=d["nodes"][0]["state"]=="FREE_RUNNING"
        if role!="sample" and not running:
            raise ValueError("Use continuous acquisition to avoid a stale calibration")
        if role!="sample" and not d["simulated"] and not optical_path_ready:
            raise ValueError("Confirm blank/reference or blocked dark path first")
        if role=="dark" and d["simulated"]:
            ensure_idle()
            old=read_settings(p,source_id)["settings"]
            closed={**old,"shutter_open":False}
            try:
                if old!=closed:
                    set_settings(p,source_id,closed)
                raw=confirmed_frame(p,source_id,closed,d["timestamp_ms"])
            finally:
                if old!=closed:
                    set_settings(p,source_id,old)
                    confirmed_frame(p,source_id,old,raw[0]["timestamp_ms"])
        elif role!="sample":
            raw=frame(p,source_id)
            records.validate_compatible([first,raw])
            if raw[0].get("timestamp_ms",0)<=d.get("timestamp_ms",0):
                raise ValueError("No fresh calibration frame. Wait for the next exposure.")
        opened=raw[0]["metadata"].get("shutterOpened","").lower()
        if (role=="dark" and opened=="true") or (role=="reference" and opened=="false"):
            raise ValueError("Shutter position inconsistent with requested role")
        raw[0]["optical_path_confirmed"]=optical_path_ready
        return records.save(raw,role,label)


@mcp.tool(annotations=READ)
def oceanview_records(role: Literal["sample","dark","reference","all"]="all",
                      limit: Annotated[int,Field(ge=1,le=100)]=20) -> dict[str,Any]:
    """List newest local raw export IDs by role. No open OceanView required."""
    return {"records":records.recent(limit,role)}


@mcp.tool(annotations=WRITE)
def oceanview_optics(sample_id: Record,dark_id: Record,reference_id: Record,
                     min_reference_counts: Annotated[float,Field(ge=0,allow_inf_nan=False)]=0,
                     wavelengths_nm: Wavelengths|None=None) -> dict[str,Any]:
    """Export dark-subtracted counts, transmittance percent and absorbance from matched saved spectra.
    Reference minus dark must exceed the threshold. Invalid cells are blank with reason codes.
    For requested wavelengths, interpolate raw counts before computing optical quantities.
    """
    return records.optical(sample_id,dark_id,reference_id,min_reference_counts,wavelengths_nm or [])


def read_input(source_id,record_id):
    if (source_id is None)==(record_id is None):
        raise ValueError("Choose exactly one of source_id for live data or record_id for an export")
    if record_id is not None:
        return records.load(record_id)
    with LOCK:
        return frame(target(),source_id)


@mcp.tool(annotations=READ)
def oceanview_analyze(source_id: Source|None=None,record_id: Record|None=None,
                      wavelengths_nm: Wavelengths|None=None,
                      bands_nm: Annotated[list[tuple[Number,Number]],Field(max_length=16)]|None=None,
                      top_peaks: Annotated[int,Field(ge=0,le=30)]=5,
                      min_prominence: Annotated[float,Field(ge=0,allow_inf_nan=False)]=0,
                      full_scale_counts: Annotated[float,Field(gt=0,allow_inf_nan=False)]|None=None) -> dict[str,Any]:
    """Analyze live OR saved XY data. Linear interpolation, trapezoidal bands, unsmoothed peaks ranked
    by prominence, widths at half prominence. If known, provide detector full scale to flag clipping.
    """
    d,x,y=read_input(source_id,record_id)
    if d["x_axis"].get("unit")!="nm":
        raise ValueError("Requires wavelength in nm")
    out=analyze(x,y,wavelengths_nm or [],bands_nm or [],top_peaks,min_prominence)
    out.update(simulated=d["simulated"],timestamp_ms=d.get("timestamp_ms"),xy_sha256=d["xy_sha256"],
               unit=d["y_axis"].get("unit"),record_id=record_id,metadata=d["metadata"])
    if full_scale_counts is not None:
        if d["y_axis"].get("unit")!="counts":
            raise ValueError("Clipping check requires counts")
        out["clipping"]={"full_scale_counts":full_scale_counts,"at_or_above":sum(v>=full_scale_counts for v in y),
                         "peak_percent":100*max(y)/full_scale_counts}
    return out


@mcp.tool(annotations=WRITE)
def oceanview_average(record_ids: Annotated[list[Record],Field(min_length=2,max_length=50)]) -> dict[str,Any]:
    """Export pointwise mean, sample SD and RSD percent for 2–50 distinct compatible same-role records."""
    frames=[records.load(k) for k in record_ids]
    records.validate_compatible(frames)
    d,x,_=frames[0]
    stamps=[a.get("timestamp_ms") for a,_,_ in frames]
    if None in stamps or len(set(stamps))!=len(stamps) or any(
            a["role"]!=d["role"] or a["metadata"].get("shutterOpened")!=d["metadata"].get("shutterOpened")
            for a,_,_ in frames):
        raise ValueError("Select different exposures with matching roles and shutter settings")
    rows=[]
    for w,values in zip(x,zip(*(f[2] for f in frames),strict=True),strict=True):
        avg=statistics.fmean(values)
        sd=statistics.stdev(values)
        rows.append([w,avg,sd,100*sd/abs(avg) if avg else None])
    return records.derived("average",d["simulated"],["nm","mean_counts","sd_counts","rsd_percent"],rows,
                           dict(record_ids=record_ids,frames=len(frames),role=d["role"],
                                summary=summarize(x,[r[1] for r in rows])))


def check_running(raw,source):
    d=raw[0]
    if (len(d["nodes"])!=1 or len(d["devices"])!=1 or d["nodes"][0]["source_id"]!=source
            or d["nodes"][0]["state"]!="FREE_RUNNING" or d.get("timestamp_ms") is None):
        raise ValueError("Need a single running acquisition with timestamps")


def record_series(p,first,sid,count,interval,waves,label,start):
    previous=None
    state="completed"
    error=None
    try:
        with open(JOB["csv"],"x",encoding="utf8",newline="") as f:
            rows=csv.writer(f)
            rows.writerow(["index","target_s","read_s","frame_ms","frame_elapsed_s","timing_error_s","record_id","peak_nm","peak_counts",
                           *[f"{nm}_nm_counts" for nm in waves]])
            for i in range(count):
                due=start+i*interval
                if STOP.wait(max(0,due-time.monotonic())):
                    state="cancelled"
                    break
                with LOCK:
                    if STOP.is_set():
                        state="cancelled"
                        break
                    raw=first if i==0 else frame(p,sid)
                    d,x,y=raw
                    check_running(raw,sid)
                    records.validate_compatible([first,raw])
                    if first[0]["metadata"].get("shutterOpened")!=d["metadata"].get("shutterOpened"):
                        raise ValueError("Shutter changed")
                    if previous is not None and d["timestamp_ms"]<=previous:
                        raise ValueError("No new frame. Increase interval.")
                    previous=d["timestamp_ms"]
                    elapsed=time.monotonic()-start
                    values=[interpolate(x,y,w) for w in waves]
                    saved=records.save(raw,"sample",label)
                    frame_elapsed=(previous-first[0]["timestamp_ms"])/1000
                    rows.writerow([i+1,i*interval,elapsed,previous,frame_elapsed,frame_elapsed-i*interval,
                                   saved["record_id"],d["summary"]["peak_x"],
                                   d["summary"]["y_max"],*values])
                    f.flush()
                    JOB.update(saved=i+1,latest_id=saved["record_id"],latest_frame_ms=previous,
                               max_abs_timing_error_s=max(JOB.get("max_abs_timing_error_s",0),abs(frame_elapsed-i*interval)))
                if i+1<count and time.monotonic()>=due+interval:
                    raise RuntimeError("Read missed the next interval. Increase interval.")
    except Exception as exc:
        state,error="failed",str(exc)
    finally:
        with LOCK:
            JOB.update(state=state,error=error,finished_utc=datetime.now(timezone.utc).isoformat())
            try:
                records.write_json(Path(JOB["sidecar"]),JOB.copy())
            except OSError as exc:
                JOB.update(error=str(exc),state="failed")


@mcp.tool(annotations=WRITE)
def oceanview_series_start(source_id: Source,count: Annotated[int,Field(ge=2,le=1000,strict=True)],
                           interval_s: Annotated[float,Field(ge=2,le=3600,allow_inf_nan=False)],
                           wavelengths_nm: Wavelengths|None=None,
                           label: Annotated[str,Field(max_length=100)]="") -> dict[str,Any]:
    """Save timed snapshots and an optional wavelength trace in this MCP process. Keep session open.
    First frame is current cache. Real timestamps recorded. Stops on repeated frames or missed deadlines.
    """
    global WORKER
    with LOCK:
        ensure_idle()
        p=target()
        start=time.monotonic()
        first=frame(p,source_id)
        check_running(first,source_id)
        records.validate_compatible([first])
        d,x,y=first
        waves=wavelengths_nm or []
        for w in waves:
            interpolate(x,y,w)
        seconds=float(d["metadata"]["integrationTimeSeconds"])*int(d["metadata"]["scansToAverage"])
        if interval_s<=seconds:
            raise ValueError("Interval must exceed the total integration time")
        uid=uuid4().hex
        tag="SIMULATED" if d["simulated"] else "UNVERIFIED"
        path=records.folder()/f"{tag}_series_{uid}.csv"
        JOB.clear()
        JOB.update(job_id=uid,state="running",source_id=source_id,label=label,saved=0,count=count,
                   interval_s=interval_s,wavelengths_nm=waves,simulated=d["simulated"],
                   csv=str(path),sidecar=str(path.with_suffix(".json")),started_utc=d["retrieved_utc"])
        STOP.clear()
        WORKER=threading.Thread(target=record_series,args=(p,first,source_id,count,interval_s,waves,label,start),daemon=True)
        WORKER.start()
        return JOB.copy()


@mcp.tool(annotations=READ)
def oceanview_series_status() -> dict[str,Any]:
    """Read the most recent timed series progress, files and errors in this MCP process."""
    with LOCK:
        return JOB.copy() or {"state":"idle"}


@mcp.tool(annotations=WRITE)
def oceanview_series_stop(job_id: str) -> dict[str,Any]:
    """Cancel the specified local timed series. Preserves all saved data and leaves OceanView running."""
    with LOCK:
        if JOB.get("job_id")!=job_id:
            raise ValueError("Call oceanview_series_status to check job_id")
        if JOB["state"]=="running":
            JOB["state"]="stopping"
            STOP.set()
        worker=WORKER
    worker.join(2)
    return oceanview_series_status()


if __name__=="__main__":
    try:
        mcp.run(transport="stdio")
    finally:
        STOP.set()
        if WORKER:
            WORKER.join(15)
