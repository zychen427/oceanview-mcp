"""Numerical operations on unsmoothed spectra, with explicit invalid data."""
from bisect import bisect_left, bisect_right
from math import fsum, isfinite, log10
from spectrum import summarize


def _finite(v):
    return type(v) in (int,float) and isfinite(v)


def _check(x,y):
    summarize(x,y)
    if any(a >= b for a,b in zip(x,x[1:])):
        raise ValueError("A strictly increasing wavelength axis is required")


def correct(sample, dark, reference):
    summarize(sample,dark)
    summarize(sample,reference)
    net, percent, absorbance = [], [], []
    for s,d,r in zip(sample,dark,reference,strict=True):
        net.append(s-d)
        t = (s-d)/(r-d) if r>d else None
        percent.append(100*t if t is not None else None)
        absorbance.append(-log10(t) if t is not None and t>0 else None)
    return dict(net=net,percent=percent,absorbance=absorbance)


def interpolate(x,y,at):
    _check(x,y)
    if not _finite(at) or not x[0]<=at<=x[-1]:
        raise ValueError(f"Requested value outside {x[0]} .. {x[-1]}")
    j = bisect_left(x,at)
    if x[j]==at:
        return y[j]
    return y[j-1]+(at-x[j-1])/(x[j]-x[j-1])*(y[j]-y[j-1])


def band(x,y,lo,hi):
    if not _finite(lo) or not _finite(hi) or not lo<hi:
        raise ValueError("Require a finite increasing wavelength range")
    a,b=interpolate(x,y,lo),interpolate(x,y,hi)
    start,end=bisect_right(x,lo),bisect_left(x,hi)
    xx=[lo,*x[start:end],hi]
    yy=[a,*y[start:end],b]
    area=fsum((xx[i]-xx[i-1])*(yy[i]+yy[i-1])/2 for i in range(1,len(xx)))
    return dict(area=area,mean=area/(hi-lo),lo=lo,hi=hi,peak_nm=xx[yy.index(max(yy))],maximum=max(yy))


def analyze(x,y,wavelengths,intervals,n_peaks,prominence):
    _check(x,y)
    samples=[dict(nm=w,value=interpolate(x,y,w)) for w in wavelengths]
    bands=[band(x,y,*pair) for pair in intervals]
    peaks=[]
    if n_peaks:
        from scipy.signal import find_peaks
        indices,stats=find_peaks(y,prominence=prominence,width=(None,None),rel_height=0.5)
        def fractional_nm(pos):
            i=int(pos)
            return float(x[i]+(pos-i)*(x[min(i+1,len(x)-1)]-x[i]))
        for j in sorted(range(len(indices)),key=lambda i:-stats["prominences"][i])[:n_peaks]:
            i=indices[j]
            peaks.append(dict(nm=x[i],value=y[i],prominence=float(stats["prominences"][j]),
                         half_prominence_width_nm=fractional_nm(stats["right_ips"][j])-fractional_nm(stats["left_ips"][j])))
    return dict(samples=samples,bands=bands,peaks=peaks,summary=summarize(x,y))
