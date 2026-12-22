"""Deterministic synthetic audio; no samples, API calls or external downloads."""
import unittest
import numpy as np
from music_analysis import _inspect_samples
from precision import key_estimate, rhythmic_tempo


class PrecisionTests(unittest.TestCase):
    rate = 22050 / 512

    def clicks(self, bpm, alternate=1.):
        y = np.zeros(int(self.rate * 30))
        i = np.round(np.arange(0, len(y), self.rate * 60 / bpm)).astype(int)
        i = i[i < len(y)]
        y[i] = np.resize([1., alternate], len(i))
        return np.convolve(y, [.3, 1., .3], mode='same')

    def test_tempo_and_alternating_accents(self):
        for bpm in (70, 90, 120, 128, 134, 140, 175):
            for alternate in (1., .45):
                with self.subTest(bpm=bpm, alternate=alternate):
                    y = self.clicks(bpm, alternate)
                    detected, candidates, quality = rhythmic_tempo(y, y, self.rate)
                    self.assertAlmostEqual(detected, bpm, delta=.25)
                    self.assertEqual(detected, candidates[0]['bpm'])
                    self.assertGreaterEqual(quality['margin'], 0.)

    def test_subdivision_in_treble_does_not_double_slow_kick(self):
        detected, _, _ = rhythmic_tempo(self.clicks(140), self.clicks(70), self.rate)
        self.assertAlmostEqual(detected, 70, delta=.25)

    def test_camelot_mapping_all_keys(self):
        major = [8,3,10,5,12,7,2,9,4,11,6,1]
        minor = [5,12,7,2,9,4,11,6,1,8,3,10]
        for root in range(12):
            for mode, third, mapping in [('A',3,minor),('B',4,major)]:
                chroma = np.zeros(12)
                chroma[[root,(root+third)%12,(root+7)%12]] = [1., .7, .8]
                _, camelot, _ = key_estimate(chroma)
                self.assertEqual(camelot, str(mapping[root])+mode)

    def test_silence_noise_and_stationary_chord(self):
        sr = 22050
        t = np.arange(sr*12)/sr
        rng = np.random.default_rng(42)
        for x in (np.zeros(len(t)),rng.normal(0,.1,len(t))):
            r = _inspect_samples(x, {}, {}, sr, None)
            self.assertIsNone(r['bpm'])
            self.assertEqual(r['camelot'],'—')
        chord = sum(.1*np.sin(2*np.pi*440*2**((n-69)/12)*t) for n in (48,51,55,60))
        r = _inspect_samples(chord, {}, {}, sr, None)
        self.assertIsNone(r['bpm'])
        self.assertEqual(r['camelot'],'5A')

    def test_mixed_kick_and_f_major(self):
        sr=22050; t=np.arange(sr*18)/sr
        x=np.zeros(len(t))
        for j,i in enumerate(np.arange(0,len(t),sr*60/140).astype(int)):
            dur=min(len(t)-i,int(sr*.13)); tt=np.arange(dur)/sr
            x[i:i+dur]+=.5*(1 if j%2==0 else .45)*np.sin(2*np.pi*55*tt)*np.exp(-tt*25)
        drums=_inspect_samples(x,{}, {},sr,None)
        self.assertEqual(drums['camelot'],'—')
        x+=sum(.08*np.sin(2*np.pi*440*2**((n-69)/12)*t) for n in (53,57,60,65))
        r=_inspect_samples(x,{}, {},sr,None)
        self.assertAlmostEqual(r['bpm'],140,delta=.25)
        self.assertEqual(r['camelot'],'7B')
