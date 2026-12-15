"""Versioned, offline constant-tempo grid and relative energy estimates."""
import numpy as np

VERSION=1

def rhythm_features(flux, x, sr, hop, bpm):
    # One-second RMS windows; relative to the loudest window, not LUFS.
    energy=[]
    for i in range(0,len(x),sr):
        a=x[i:i+sr]; energy.append(float(np.sqrt(np.mean(a.astype(np.float64)**2))))
    peak=max(energy,default=0)
    relative=[round(v/peak,4) if peak else 0.0 for v in energy]
    result=dict(version=VERSION,energy_step_seconds=1,energy=relative,beatgrid=None,phrase_candidates=[],low_energy_regions=[])
    start=None
    for i,v in enumerate(relative+[1.0]):
        if v<0.35 and start is None:start=i
        elif v>=0.35 and start is not None:
            if i-start>=4:result['low_energy_regions'].append([start,min(i,len(x)/sr)])
            start=None
    if not bpm:return result
    period=60/bpm; y=np.asarray(flux,dtype=float); t=np.arange(len(y))*hop/sr+1024/sr
    weights=np.maximum(y-np.median(y),0)
    if weights.sum()<=0:return result
    z=np.sum(weights*np.exp(2j*np.pi*t/period))/weights.sum()
    confidence=float(abs(z)); phase=float(np.angle(z)%(2*np.pi)*period/(2*np.pi))
    if confidence<0.12:return result
    beats=np.arange(phase,len(x)/sr,period)
    result['beatgrid']=dict(bpm=bpm,offset_seconds=round(phase,5),phase_confidence=round(confidence,4),constant_tempo=True,beat_count=len(beats))
    # Grid-relative markers only: not verified downbeats or phrases.
    result['phrase_candidates']=[dict(beats=n,offset_seconds=round(phase,5),interval_seconds=round(n*period,5)) for n in (16,32,64)]
    return result
