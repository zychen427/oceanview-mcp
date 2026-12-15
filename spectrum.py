"""Numerical validation and lossless export for a single OceanView XY frame."""
import csv
from datetime import datetime, timezone
from math import isfinite
from pathlib import Path
from uuid import uuid4


def summarize(x: list, y: list) -> dict:
    if not x or len(x) != len(y):
        raise ValueError("Expected equal, nonempty axes")
    if any(type(v) not in (float, int) or not isfinite(v) for a in (x,y) for v in a):
        raise ValueError("A frame contains a non-finite or non-numeric value")
    peak = max(y)
    return dict(count=len(x), x_min=min(x), x_max=max(x), y_min=min(y), y_max=peak,
                peak_x=x[y.index(peak)])


def save_csv(folder: Path, x: list, y: list, *, simulated: bool = False) -> Path:
    summarize(x,y)
    tag = "SIMULATED" if simulated else "UNVERIFIED"
    stem = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = folder / f"{tag}_{stem}_{uuid4().hex}.csv"
    with dest.open("x", encoding="utf-8", newline="") as handle:
        rows = csv.writer(handle)
        rows.writerow(("x","y"))
        rows.writerows(zip(x,y,strict=True))
    return dest
