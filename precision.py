"""Offline tempo and key estimates; scores are heuristic, not probabilities."""
import numpy as np
PROFILES=[[6.35,2.23,3.48,2.33,4.38,4.09,2.52,5.19,2.39,3.66,2.29,2.88],[6.33,2.68,3.52,5.38,2.60,3.53,2.54,4.75,3.98,2.69,3.34,3.17]]
def tempo(flux, rate, preferred=None):
    y=np.asarray(flux,dtype=float); y=y-y.mean() if len(y) else y
    if len(y)<rate*4 or np.std(y)<.02:return None,[]
    ac=np.fft.irfft(abs(np.fft.rfft(y,n=2*len(y)))**2)[:len(y)]; ac/=ac[0]
    lo=max(2,int(60*rate/190)); hi=min(len(ac)//3,int(60*rate/65)+1)
    candidates=[]
    for i in range(lo,hi):
        a,b,c=ac[i-1:i+2]
        if b<.15 or b<a or b<c:continue
        delta=np.clip(.5*(a-c)/(a-2*b+c),-.5,.5) if a-2*b+c<0 else 0
        bpm=60*rate/(i+delta)
        if not 65<=bpm<=190:continue
        score=float(b)-.08*i/hi+(.12*float(ac[2*i]) if 2*i<len(ac) else 0)
        candidates.append(dict(bpm=round(float(bpm),3),score=round(score,4)))
    candidates.sort(key=lambda c:c['score'],reverse=True)
    if preferred and candidates:
        best=candidates[0]
        alternatives=[c for c in candidates if preferred[0]<=c['bpm']<=preferred[1] and c['score']>=best['score']*.38 and min(abs(c['bpm']/best['bpm']-2),abs(best['bpm']/c['bpm']-2))<.06]
        if alternatives and not preferred[0]<=best['bpm']<=preferred[1]:
            chosen=alternatives[0];candidates.remove(chosen);candidates.insert(0,chosen)
    return (candidates[0]['bpm'] if candidates else None),candidates[:5]
def key_name(mode, pitch):
    return 'C C# D D# E F F# G G# A A# B'.split()[pitch]+(' minor' if mode else ' major')

def key_summary(quality):
    if not quality: return 'Non determinabile'
    return f"{quality.get('confidence','non valutata')} | Alternativa: {quality.get('alternative','—')}"

def key_estimate(chroma):
    chroma=np.asarray(chroma,dtype=float)
    if chroma.shape!=(12,) or not np.isfinite(chroma).all() or chroma.std()<1e-8 or np.count_nonzero(chroma>.15*chroma.max())<3:return '—','—',None
    scores=sorted([(float(np.corrcoef(chroma,np.roll(p,k))[0,1]),m,k) for m,p in enumerate(PROFILES) for k in range(12)],reverse=True)
    s,m,k=scores[0]; margin=s-scores[1][0]
    # Weak tonal evidence is not a valid key (e.g. percussion or noise).
    if s<.55 or margin<.025:return '—','—',None
    key='C C# D D# E F F# G G# A A# B'.split()[k]+(' minor' if m else ' major')
    return key,str(((k*7+(4 if m else 7))%12)+1)+('A' if m else 'B'),dict(correlation=round(s,4),margin=round(margin,4),confidence=('alta' if s>=.75 and margin>=.15 else 'media' if s>=.55 and margin>=.07 else 'bassa'),alternative=key_name(scores[1][1],scores[1][2]))

TEMPO_PROFILES={'Universale':None,'Elettronica':(110,160),'Progressive House':(115,135),'Trance':(125,150),'Techno':(120,165),'House':(115,135),'Drum & Bass':(160,185)}

def rhythmic_tempo(flux, bass, rate, preferred=None):
    """Fuse broadband and low-frequency onset evidence across sections."""
    streams=[]
    for signal,weight,is_bass in ((flux,1.,False),(bass,1.3,True)):
        y=np.asarray(signal,dtype=float)
        if len(y)<rate*4 or not np.isfinite(y).all():continue
        parts=[y]+[p for p in np.array_split(y,3) if len(p)>=rate*12]
        for part in parts:
            _, candidates=tempo(part,rate)
            if candidates:streams.append((candidates,weight/len(parts),is_bass))
    clusters=[]
    for candidates,weight,is_bass in streams:
        for c in candidates:
            b=c['bpm']; s=max(0,c['score'])*weight
            match=next((v for v in clusters if abs(v[0]-b)<1),None)
            if match is None:clusters.append([b,s,1,s if is_bass else 0.,int(is_bass)])
            else:match[0]=(match[0]*match[1]+b*s)/(match[1]+s);match[1]+=s;match[2]+=1;match[3]+=s if is_bass else 0.;match[4]+=int(is_bass)
    clusters.sort(key=lambda v:v[1],reverse=True)
    if not clusters:return None,[],None
    best=clusters[0]
    # Alternating kick accents can make the two-beat lag stronger than the
    # actual beat lag. Promote double tempo only with corroborating low-band
    # evidence, not merely because the number is below 100 BPM.
    doubled=next((v for v in clusters if abs(v[0]/best[0]-2)<.06 and
                  best[3]>0 and v[3]>=.55*best[3] and v[4]>=1 and
                  v[1]>=.45*best[1]),None)
    if doubled:
        clusters.remove(doubled);clusters.insert(0,doubled)
        best=doubled
    if preferred and not preferred[0]<=best[0]<=preferred[1]:
        alt=next((v for v in clusters if preferred[0]<=v[0]<=preferred[1] and v[1]>=best[1]*.38 and abs(max(v[0],best[0])/min(v[0],best[0])-2)<.06),None)
        if alt:clusters.remove(alt);clusters.insert(0,alt)
    chosen=clusters[0]; rival=max((v[1] for v in clusters[1:]),default=0)
    margin=max(0.,(chosen[1]-rival)/max(chosen[1],1e-9))
    quality={'confidence':'alta' if margin>.3 and chosen[2]>=3 else 'media' if margin>.1 else 'bassa','margin':round(margin,3),'support':chosen[2]}
    octave=next((v for v in clusters[1:] if abs(max(v[0],chosen[0])/min(v[0],chosen[0])-2)<.06 and v[1]>=.35*chosen[1]),None)
    if octave:
        quality['octave_alternative']=round(octave[0],3)
        if quality['confidence']=='alta':quality['confidence']='media'
    bpm=_refine_beat_rate(chosen[0],bass,flux,rate)
    return bpm,[dict(bpm=bpm if i==0 else round(v[0],3),score=round(v[1],4)) for i,v in enumerate(clusters[:5])],quality


def _refine_beat_rate(bpm,bass,flux,rate):
    """Reduce frame-grid rounding bias using phase coherence in short windows."""
    grid=np.linspace(max(65,bpm*.985),min(190,bpm*1.015),41)
    scores=np.zeros(len(grid)); support=0
    for signal,weight in ((bass,1.3),(flux,1.)):
        y=np.asarray(signal,dtype=float)
        if len(y)<rate*8 or not np.isfinite(y).all():continue
        size=min(len(y),int(rate*20))
        for start in sorted(set(np.linspace(0,len(y)-size,3,dtype=int))):
            v=y[start:start+size]; w=np.maximum(v-np.median(v),0)
            if w.sum()<=1e-9:continue
            # Only local peaks; avoids timing jitter from wide onset envelopes.
            peaks=np.flatnonzero((w[1:-1]>=w[:-2]) & (w[1:-1]>w[2:]) & (w[1:-1]>.10*w.max()))+1
            if len(peaks)<8:continue
            phase=np.exp(2j*np.pi*grid[:,None]*peaks[None,:]/(60*rate))
            coherence=np.abs((phase*w[peaks]).sum(axis=1))/w[peaks].sum()
            if coherence.max()<.35:continue
            scores+=weight*coherence;support+=1
    if not support:return round(bpm,3)
    i=int(scores.argmax())
    # A boundary maximum may mean drift or a competing pulse, not a refinement.
    return round(float(grid[i]) if 0<i<len(grid)-1 else bpm,3)
