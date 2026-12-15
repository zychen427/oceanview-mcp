"""Immutable OceanView exports. Paths in sidecars are informational, never followed."""
import csv
import hashlib
import io
import json
import re
from pathlib import Path
from uuid import uuid4
from datetime import datetime, timezone
from spectrum import save_csv, summarize
from optics import correct, interpolate

ROOT=Path(__file__).resolve().parent
EXPORT=ROOT/"exports"
ID=r"(?:SIMULATED|UNVERIFIED)_\d{8}T\d{6}Z_[a-f0-9]{32}"


def folder():
    EXPORT.mkdir(exist_ok=True)
    if EXPORT.resolve()!=EXPORT:
        raise ValueError("Exports must be a local project directory")
    return EXPORT


def write_json(path,body):
    with path.open("x",encoding="utf8") as f:
        json.dump(body,f,indent=2,ensure_ascii=False,allow_nan=False)


def save(raw,role="sample",label=""):
    d,x,y=raw
    path=save_csv(folder(),x,y,simulated=d["simulated"])
    manifest=dict(d,role=role,label=label,record_id=path.stem,csv=str(path),
                  sidecar=str(path.with_suffix(".json")),csv_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    write_json(path.with_suffix(".json"),manifest)
    return manifest


def load(record_id):
    if not re.fullmatch(ID,record_id):
        raise ValueError("Select an export record_id, not a path")
    path=folder()/(record_id+".csv")
    meta=path.with_suffix(".json")
    if any(p.resolve()!=p or not p.is_file() for p in (path,meta)):
        raise ValueError("Record missing or linked outside exports")
    d=json.loads(meta.read_text(encoding="utf8"))
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=d["csv_sha256"]:
        raise ValueError("CSV SHA-256 mismatch")
    reader=csv.reader(io.StringIO(raw.decode("utf8")))
    if next(reader,None)!=["x","y"]:
        raise ValueError("Invalid XY columns")
    x,y=[list(map(float,a)) for a in zip(*reader,strict=True)]
    summarize(x,y)
    if hashlib.sha256(json.dumps([x,y],separators=(",",":")).encode()).hexdigest()!=d["xy_sha256"]:
        raise ValueError("XY checksum mismatch")
    if d.get("record_id",record_id)!=record_id or record_id.startswith("SIMULATED_")!=d["simulated"]:
        raise ValueError("Record identity mismatch")
    d.setdefault("record_id",record_id)
    d.setdefault("role","sample")
    return d,x,y


def recent(limit,role):
    out=[]
    for path in sorted(folder().glob("*.json"),key=lambda p:p.stat().st_mtime_ns,reverse=True):
        if not re.fullmatch(ID,path.stem) or path.resolve()!=path:
            continue
        try:
            d=json.loads(path.read_text(encoding="utf8"))
            if role=="all" or d.get("role","sample")==role:
                out.append(dict(record_id=path.stem,role=d.get("role","sample"),label=d.get("label",""),
                                source_id=d["source_id"],utc=d["retrieved_utc"],simulated=d["simulated"]))
        except (KeyError,ValueError,OSError):
            continue
        if len(out)==limit:
            break
    return out


def validate_compatible(frames):
    d,x,_=frames[0]
    common=("source_id","devices","pid","simulated","x_axis","y_axis","process_started")
    required=("integrationTimeSeconds","scansToAverage","boxcarWidth")
    if len(d["devices"])!=1 or d["x_axis"].get("unit")!="nm" or d["y_axis"].get("unit")!="counts":
        raise ValueError("Require one device and nm/counts data")
    if any(k not in d["metadata"] for k in required):
        raise ValueError("Missing integration/averaging/boxcar metadata")
    for other,axis,_ in frames[1:]:
        if axis!=x or any(other.get(k)!=d.get(k) for k in common):
            raise ValueError("Source, session, units or wavelength grid mismatch")
        if any(d["metadata"].get(k)!=other["metadata"].get(k) for k in required):
            raise ValueError("Acquisition settings mismatch")


def derived(tag,simulated,columns,rows,info):
    prefix="SIMULATED" if simulated else "UNVERIFIED"
    path=folder()/f"{prefix}_{tag}_{uuid4().hex}.csv"
    with path.open("x",encoding="utf8",newline="") as f:
        writer=csv.writer(f)
        writer.writerow(columns)
        writer.writerows(rows)
    result=dict(info,simulated=simulated,csv=str(path),sidecar=str(path.with_suffix(".json")),
                csv_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),utc=datetime.now(timezone.utc).isoformat())
    write_json(path.with_suffix(".json"),result)
    return result


def optical(sample_id,dark_id,reference_id,min_reference_counts,wavelengths=()):
    frames=[load(r) for r in (sample_id,dark_id,reference_id)]
    if [f[0]["role"] for f in frames]!=["sample","dark","reference"]:
        raise ValueError("Expected sample, dark and reference records in that order")
    validate_compatible(frames)
    if len({f[0].get("timestamp_ms") for f in frames})!=3 or any(f[0].get("timestamp_ms") is None for f in frames):
        raise ValueError("Need three distinct frame timestamps")
    (d,x,s),(_,_,dark),(_,_,ref)=frames
    vals=correct(s,dark,ref)
    flags=[]
    for i,(v,r,b) in enumerate(zip(s,ref,dark)):
        if r-b<=min_reference_counts:
            status="reference_too_low"
            vals["percent"][i]=vals["absorbance"][i]=None
        elif v<=b:
            status="sample_nonpositive"
        elif v>r:
            status="above_100_percent"
        else:
            status="ok"
        flags.append(status)
    readings=[]
    for nm in wavelengths:
        v,b,r=(interpolate(x,y,nm) for y in (s,dark,ref))
        q=correct([v],[b],[r])
        low=r-b<=min_reference_counts
        readings.append(dict(nm=nm,net_counts=v-b,percent=None if low else q["percent"][0],
                             absorbance=None if low else q["absorbance"][0],
                             flag="reference_too_low" if low else "sample_nonpositive" if v<=b
                             else "above_100_percent" if v>r else "ok"))
    info=dict(readings=readings,records=[dict(record_id=f[0]["record_id"],sha256=f[0]["csv_sha256"]) for f in frames],
              min_reference_counts=min_reference_counts,points=len(x),
              valid_absorbance=sum(v is not None for v in vals["absorbance"]),
              flags={v:flags.count(v) for v in sorted(set(flags))})
    return derived("optics",d["simulated"],
                   ["nm","sample","dark","reference","net_counts","T_percent","absorbance","flag"],
                   zip(x,s,dark,ref,vals["net"],vals["percent"],vals["absorbance"],flags,strict=True),info)
