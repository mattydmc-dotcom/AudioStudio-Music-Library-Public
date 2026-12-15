"""Conservative section candidates from relative RMS and spectral flux."""
import numpy as np

def sections(energy, flux, frame_seconds, duration, grid=None):
    e=np.asarray(energy,dtype=float); f=np.asarray(flux,dtype=float)
    if not len(e) or duration<=0:return dict(version=1,sections=[],transition_candidates=[])
    activity=np.zeros(len(e)); idx=np.minimum((np.arange(len(f))*frame_seconds).astype(int),len(e)-1)
    if len(f):
        activity=np.bincount(idx,weights=f,minlength=len(e))/np.maximum(1,np.bincount(idx,minlength=len(e)))
    scale=np.percentile(activity,90)
    if scale>0:activity=np.clip(activity/scale,0,1)
    score=.75*e+.25*activity
    smooth=np.array([np.median(score[max(0,i-2):i+3]) for i in range(len(e))])
    labels=np.where(smooth<.30,'low_energy',np.where(smooth>.65,'high_energy','moderate_energy'))
    boundaries=[0]+[i for i in range(1,len(e)) if labels[i]!=labels[i-1]]+[len(e)]
    # Merge short runs into adjacent section; avoid false precision.
    while len(boundaries)>2:
        short=next((j for j in range(len(boundaries)-1) if boundaries[j+1]-boundaries[j]<4),None)
        if short is None:break
        del boundaries[short if short>0 else 1]
    result=[]
    for a,b in zip(boundaries,boundaries[1:]):
        v=float(np.mean(smooth[a:b])); kind='low_energy' if v<.30 else 'high_energy' if v>.65 else 'moderate_energy'
        if a==0 and kind!='high_energy':kind='intro_candidate'
        elif b==len(e) and kind!='high_energy':kind='outro_candidate'
        elif kind=='low_energy':kind='breakdown_candidate'
        result.append(dict(start_seconds=float(a),end_seconds=min(float(b),duration),kind=kind,energy=round(v,4)))
    transitions=[]
    if grid and grid.get('bpm',0)>0:
        period=60/grid['bpm']; offset=grid['offset_seconds']
        for left,right in zip(result,result[1:]):
            if abs(left['energy']-right['energy'])<.2:continue
            t=right['start_seconds']; beat=round((t-offset)/period); snapped=offset+beat*period
            if 0<=snapped<duration:transitions.append(dict(seconds=round(snapped,4),beat_index=beat,kind='energy_change',direction='rise' if right['energy']>left['energy'] else 'fall'))
    return dict(version=1,sections=result,transition_candidates=transitions)
