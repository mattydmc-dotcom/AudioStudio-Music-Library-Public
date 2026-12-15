"""Offline analysis, independent of the GUI. BPM/key are estimates."""
import json, subprocess, tempfile, numpy as np
from rhythm import rhythm_features
from structure import sections
from precision import rhythmic_tempo, key_estimate

ANALYSIS_VERSION = 7

def inspect_audio(path, ffmpeg, ffprobe, preferred=None, *, disk_backed=False):
    def call(args):
        return subprocess.check_output(args, stderr=subprocess.PIPE, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    meta=json.loads(call([ffprobe,'-v','error','-select_streams','a:0','-show_streams','-show_format','-of','json',str(path)]))
    s=meta['streams'][0]; f=meta['format']; sr=22050
    args=[ffmpeg,'-v','error','-i',str(path),'-map','0:a:0','-ac','1','-ar',str(sr),'-f','f32le','-']
    if disk_backed is None:
        # Unknown duration uses the safer disk-backed route.
        try:
            duration = float(s.get('duration') or f.get('duration'))
            disk_backed = not np.isfinite(duration) or duration <= 0 or duration >= 1200
        except (TypeError, ValueError):
            disk_backed = True
    if not disk_backed:
        return _inspect_samples(np.frombuffer(call(args),dtype='<f4'),s,f,sr,preferred)
    with tempfile.TemporaryFile() as pcm:
        subprocess.run(args,stdout=pcm,stderr=subprocess.PIPE,check=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        size=pcm.tell()
        if size<4096*4 or size%4:
            raise ValueError('Audio troppo breve o PCM non valido')
        x=np.memmap(pcm,dtype='<f4',mode='r',shape=(size//4,))
        try:
            return _inspect_samples(x,s,f,sr,preferred)
        finally:
            x._mmap.close()

def _inspect_samples(x,s,f,sr,preferred):
    if len(x)<4096: raise ValueError('Audio troppo breve')
    hop=512; n=2048; win=np.hanning(n); harmonic_win=np.hanning(8192); freqs=np.fft.rfftfreq(n,1/sr)
    chroma=np.zeros(12); spectrum=np.zeros(len(freqs)); flux=[]; bass=[]; prev=None; low=(freqs>=30)&(freqs<=150)
    valid=(freqs>=55)&(freqs<=5000); notes=np.round(69+12*np.log2(freqs[valid]/440)).astype(int)%12
    for i in range(0,len(x)-n+1,hop):
        mag=np.abs(np.fft.rfft(x[i:i+n]*win)); spectrum+=mag**2
        if i % (hop*4)==0 and i+8192<=len(x):
            hm=np.abs(np.fft.rfft(x[i:i+8192]*harmonic_win))
            peaks=np.where((hm[1:-1]>hm[:-2]) & (hm[1:-1]>hm[2:]))[0]+1
            peaks=peaks[(peaks*sr/8192>=55)&(peaks*sr/8192<=2500)]
            if len(peaks):
                a,b,c=np.log(np.maximum(hm[peaks-1],1e-12)),np.log(np.maximum(hm[peaks],1e-12)),np.log(np.maximum(hm[peaks+1],1e-12))
                offset=np.clip(.5*(a-c)/np.minimum(a-2*b+c,-1e-12),-.5,.5)
                pitch=np.round(69+12*np.log2((peaks+offset)*sr/8192/440)).astype(int)%12
                # Normalize each harmonic frame to reduce dominance of loud sections.
                weights=np.sqrt(hm[peaks])
                frame=np.bincount(pitch,weights=weights,minlength=12)
                if frame.sum()>0 and hm[peaks].max()>1e-3:
                    chroma+=frame/frame.sum()
        z=np.log1p(mag); onset=np.zeros_like(z) if prev is None else np.maximum(z-prev,0); flux.append(onset.sum()); bass.append(onset[low].sum()); prev=z
    bpm,candidates,tempo_quality=rhythmic_tempo(flux,bass,sr/hop,preferred)
    key,camelot,key_quality=key_estimate(chroma)
    wave=[float(np.max(np.abs(a))) for a in np.array_split(x,min(500,len(x)))]; bands=[float(np.sqrt(spectrum[(freqs>=a)&(freqs<b)].sum())) for a,b in zip([20,60,120,250,500,1000,2000,4000,8000],[60,120,250,500,1000,2000,4000,8000,11025])]
    rhythm=rhythm_features(flux,x,sr,hop,bpm)
    structure=sections(rhythm["energy"],flux,hop/sr,len(x)/sr,rhythm["beatgrid"])
    return dict(analysis_version=ANALYSIS_VERSION,structure=structure,tempo_candidates=candidates,tempo_quality=tempo_quality,key_quality=key_quality,rhythm=rhythm,codec=s.get('codec_name'),bitrate=s.get('bit_rate',f.get('bit_rate')),sample_rate=s.get('sample_rate'),bits=s.get('bits_per_raw_sample') or s.get('bits_per_sample') or None,duration=f.get('duration'),size=f.get('size'),bpm=bpm,key=key,camelot=camelot,wave=wave,bands=bands)
