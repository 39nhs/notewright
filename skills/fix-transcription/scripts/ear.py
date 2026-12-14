#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ear.py - measure a recording on a bar/cell grid and compare it with a MIDI transcription of it.

    python ear.py <song folder> [--mid FILE] <command> ...

The song folder holds `original.wav`, the transcription `*.mid` and `song.json`:
    {"title": "...", "bpm": 77.0, "num": 4, "t0": 0.823, "shift": 0.0, "swing": [0, 0.333, 0.5, 0.833], "pickup_beats": 1, "mid": "x.mid"}
    bpm, num   one fixed tempo and beats per bar, measured from the audio (`tempo`)
    t0         seconds of the first beat of the first FULL bar in the audio
    shift      audio seconds = MIDI seconds + shift (`offset`)
    swing      optional: where the four cells of a beat sit, as fractions of the beat
    pickup_beats  optional: the song starts with a pickup; written MIDI then gets one extra bar in front
    mid        optional: the transcription file, when the folder holds more than one .mid

A bar is num*4 cells (16 in 4/4); a cell index counts from the first full bar (cell 0 = t0), `bar` from 1.
Levels are dB re full scale of one pitch (a single-bin DFT at that pitch); they are only comparable inside one song.

Needs numpy and scipy; `view` also needs matplotlib. Every command prints plain text. Use it as a module from a fix script:
    import ear; S = ear.Song(folder); S.tone(p, t, w); S.onset(p, c); S.heard(p, c); S.kk(c); S.hi_cell(c); S.rise('snare', c)
"""
import os
import sys
import json
import math
import glob
import argparse
import collections

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import midi_io  # noqa: E402

PLO, PHI = 21, 108          # A0 .. C8: rows of the semitone spectrogram
HOP = 1024
NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
BANDS = {'low': (40, 110), 'kick1': (55, 75), 'kickA': (66, 88), 'kickB': (98, 125), 'body': (120, 250),
         'snare': (1500, 5000), 'click': (2500, 6000), 'hi': (7000, 14000)}
DRUM = {35: 'K', 36: 'K', 37: 'r', 38: 'S', 39: 'p', 40: 'S', 42: 'h', 44: 'h', 46: 'o', 49: 'C', 51: 'R', 52: 'X', 57: 'C'}


def nn(p):
    return '%s%d' % (NAMES[p % 12], p // 12 - 1)


def pitch(s):
    """'F#2' or '42' -> MIDI number"""
    s = str(s)
    if s.lstrip('-').isdigit():
        return int(s)
    i = 2 if len(s) > 2 and s[1] in '#b' else 1
    p = NAMES.index(s[0].upper() + ('#' if s[1:i] == '#' else '')) - (1 if s[1:i] == 'b' else 0)
    return p + 12 * (int(s[i:]) + 1)


def bars_of(spec):
    """'9-12' / '1,3,5' / '1-8,33-48' -> list of bars"""
    out = []
    for x in str(spec).split(','):
        a, _, b = x.partition('-')
        out += list(range(int(a), int(b or a) + 1))
    return out


def read_wav(path, side=False):
    """(rate, samples in -1..1); side = half the difference of the channels: what is panned or wide, without the centred bass, kick and lead"""
    from scipy.io import wavfile
    sr, x = wavfile.read(path)
    if x.dtype.kind == 'i':
        x = x.astype(np.float32) / float(2 ** (8 * x.dtype.itemsize - 1))
    elif x.dtype.kind == 'u':
        x = (x.astype(np.float32) - 128.0) / 128.0
    else:
        x = x.astype(np.float32)
    if side:
        if x.ndim < 2 or x.shape[1] < 2:
            raise SystemExit('--side needs a stereo recording')
        return sr, (x[:, 0] - x[:, 1]) / 2
    return sr, (x.mean(axis=1) if x.ndim > 1 else x)


def _stft(x, sr, nper, hop, frames=256):
    """|STFT| frame for frame as scipy.signal.stft(boundary='zeros', padded=True) gives it, a block of frames at a time
    (start frame, magnitudes): the whole song at once takes 1.5 GB for three minutes."""
    from scipy.signal import stft
    x = np.concatenate([np.zeros(nper // 2, x.dtype), x, np.zeros(nper // 2, x.dtype)])
    x = np.concatenate([x, np.zeros((-(len(x) - nper) % hop) % nper, x.dtype)])
    n = (len(x) - nper) // hop + 1
    for i in range(0, n, frames):
        j = min(n, i + frames)
        _, _, Z = stft(x[i * hop:(j - 1) * hop + nper], fs=sr, nperseg=nper, noverlap=nper - hop, window='hann', padded=False, boundary=None)
        yield i, np.abs(Z)


def compute_spec(x, sr):
    """Semitone spectrogram S[pitch - PLO, frame] (long windows for low notes) and broadband percussive flux."""
    out = None
    for nper, plo, phi in ((16384, PLO, 47), (8192, 48, 71), (4096, 72, PHI)):
        rows = []
        for p in range(plo, phi + 1):
            fc = 440.0 * 2 ** ((p - 69) / 12.0)
            lo, hi = fc * 2 ** (-0.4 / 12), fc * 2 ** (0.4 / 12)
            b0 = max(1, int(np.floor(lo / (sr / nper))))
            rows.append((p, b0, max(b0 + 1, int(np.ceil(hi / (sr / nper))) + 1)))
        for i, mag in _stft(x, sr, nper, HOP):
            mag = mag.astype(np.float32)
            if out is None:
                out = np.zeros((PHI - PLO + 1, len(x) // HOP + 3), np.float32)
            n = min(out.shape[1] - i, mag.shape[1])
            for p, b0, b1 in rows:
                out[p - PLO, i:i + n] = mag[b0:b1, :n].max(axis=0) * (nper / 8192.0) ** -1.0
            last = i + mag.shape[1]
        out = out[:, :min(out.shape[1], last)]
    k = lambda f: int(round(f * 1024.0 / sr))      # noqa: E731
    cuts = dict(flux=(0, None), lowflux=(0, k(344.5)), midflux=(k(344.5), k(3445)), hiflux=(k(6890.6), None))
    flux = {key: [] for key in cuts}
    prev = None
    for i, m in _stft(x, sr, 1024, 256, 4096):
        m = m if prev is None else np.concatenate([prev, m], axis=1)
        d = np.maximum(0, np.diff(m, axis=1))
        for key, (a, b) in cuts.items():
            flux[key].append(d[a:b].sum(axis=0))
        prev = m[:, -1:]
    return dict(S=out, sr=sr, **{key: np.concatenate(v) for key, v in flux.items()})


class Song:
    def __init__(self, folder, mid=None, side=False):
        self.folder = os.path.abspath(folder)
        with open(os.path.join(self.folder, 'song.json'), encoding='utf-8') as f:
            self.cfg = json.load(f)
        self.bpm = float(self.cfg['bpm'])
        self.num = int(self.cfg.get('num', 4))
        self.t0 = float(self.cfg.get('t0', 0.0))
        self.shift = float(self.cfg.get('shift', 0.0))
        self.beat = 60.0 / self.bpm
        self.barlen = self.beat * self.num
        self.cpb = self.num * 4
        self.off = list(self.cfg.get('swing', [0.0, 0.25, 0.5, 0.75]))
        self._mid = mid or self.cfg.get('mid')
        self.side = side
        self._wav = self._spec = self._midi = self._map = None
        self._tc, self._env, self._hi = {}, {}, {}

    # ── files
    @property
    def wav(self):
        if self._wav is None:
            self._wav = read_wav(os.path.join(self.folder, 'original.wav'), self.side)
        return self._wav

    @property
    def sr(self):
        return self.wav[0]

    @property
    def x(self):
        return self.wav[1]

    @property
    def spec(self):
        if self._spec is None:
            p = os.path.join(self.folder, 'spec_side.npz' if self.side else 'spec.npz')
            if not os.path.exists(p):
                self.prep()
            d = np.load(p)
            self._spec = {k: d[k] for k in d.files}
            self._spec.setdefault('sr', 44100)
        return self._spec

    def prep(self):
        d = compute_spec(self.x, self.sr)
        np.savez_compressed(os.path.join(self.folder, 'spec_side.npz' if self.side else 'spec.npz'), **d)
        self._spec = None
        return d

    @property
    def fr(self):
        return float(self.spec['sr']) / HOP

    @property
    def total(self):
        return self.spec['S'].shape[1] / self.fr

    @property
    def nbars(self):
        return int((self.total - self.t0) / self.barlen) + 1

    def mid_path(self, mid=None):
        mid = mid or self._mid
        if mid:
            return mid if os.path.isabs(mid) or os.path.exists(mid) else os.path.join(self.folder, mid)
        c = sorted(glob.glob(os.path.join(self.folder, '*.mid')))
        if len(c) != 1:
            raise SystemExit('%d .mid files in the folder: name the transcription with --mid or "mid" in song.json' % len(c))
        return c[0]

    @property
    def midi(self):
        if self._midi is None:
            m = midi_io.load(self.mid_path())
            f = midi_io.tick_to_sec(m)
            notes, drums = [], []
            for ti, tr in enumerate(m['tracks']):
                for n in tr['notes']:
                    t = f(n['t']) + self.shift
                    e = dict(t=t, d=f(n['t'] + n['d']) + self.shift - t, p=n['p'], tr=ti, ch=n['ch'], v=n['v'])
                    (drums if n['ch'] == 9 else notes).append(e)
            notes.sort(key=lambda n: (n['t'], n['p']))
            drums.sort(key=lambda n: (n['t'], n['p']))
            self._midi = (m, notes, drums)
        return self._midi

    @property
    def notes(self):
        return self.midi[1]

    @property
    def drums(self):
        return self.midi[2]

    # ── grid
    def bar_t(self, bar):
        return self.t0 + (bar - 1) * self.barlen

    def bar_of(self, c):
        return c // self.cpb + 1

    def at(self, bar, c):
        return (bar - 1) * self.cpb + c

    def cell_beats(self, c):
        return c // 4 + self.off[c % 4]

    def cell_t(self, c):
        return self.t0 + self.cell_beats(c) * self.beat

    def cell(self, t):
        """nearest cell of a time in the AUDIO (follows the swing)"""
        x = (t - self.t0) / self.beat
        b = math.floor(x)
        f = x - b
        k = min(range(5), key=lambda i: abs(f - (self.off + [1.0])[i]))
        return b * 4 + k

    def _build(self):
        """Transcribed onset time -> (cell, seconds off that cell). Transcriptions drift by tens of ms in blocks, so each onset
        takes the cell whose error continues smoothly from the onset before it (dynamic programming), on a STRAIGHT 16th grid:
        transcribers write swung notes on straight positions."""
        ts = sorted({round(n['t'], 4) for n in list(self.notes) + list(self.drums)})
        groups = []
        for t in ts:
            if groups and t - groups[-1][-1] < 0.012:
                groups[-1].append(t)
            else:
                groups.append([t])
        if not groups:
            return {}
        gt = [sum(g) / len(g) for g in groups]
        ct = self.beat / 4
        cand = []
        for t in gt:
            x = (t - self.t0) / ct
            f = math.floor(x)
            cand.append([(f, (x - f) * ct), (f + 1, (x - f - 1) * ct)])
        cost = [[0.2 * abs(e) for c, e in cand[0]]]
        back = [[0, 0]]
        for i in range(1, len(gt)):
            row, bk = [], []
            for c, e in cand[i]:
                best, bj = 1e9, 0
                for j, (c0, e0) in enumerate(cand[i - 1]):
                    if c < c0:
                        continue
                    v = cost[-1][j] + abs(e - e0) + 0.2 * abs(e) + (0.05 if c == c0 else 0.0)
                    if v < best:
                        best, bj = v, j
                row.append(best)
                bk.append(bj)
            cost.append(row)
            back.append(bk)
        k = 0 if cost[-1][0] <= cost[-1][1] else 1
        pick = [0] * len(gt)
        for i in range(len(gt) - 1, -1, -1):
            pick[i] = k
            k = back[i][k]
        m = {}
        for g, (cs, kk) in zip(groups, zip(cand, pick)):
            for t in g:
                m[t] = cs[kk]
        return m

    def q(self, n):
        """a transcribed note -> dict(c cell, d cells, p, v=100, tr)"""
        if self._map is None:
            self._map = self._build()
        c, e = self._map[round(n['t'], 4)]
        x = (n['t'] + n['d'] - e - self.t0) / (self.beat / 4)
        return dict(c=c, d=max(c + 1, int(round(x))) - c, p=n['p'], v=100, tr=n['tr'])

    # ── one pitch, straight from the waveform
    def win(self, p):
        f = 440 * 2 ** ((p - 69) / 12)
        return float(min(0.13, max(0.04, 2.6 / (f * 0.0595))))      # 2.6 periods of the semitone spacing: neighbours separate

    def tone(self, p, t, w=None, x=None):
        """level (dB) of pitch p in the window that STARTS at t and lasts w seconds"""
        w = w or self.win(p)
        own = x is None
        k = (p, round(t, 4), w)
        if own and k in self._tc:
            return self._tc[k]
        x = self.x if own else x
        n = int(w * self.sr)
        a = int(t * self.sr)
        if a < 0 or a + n > len(x):
            return -99.0
        seg = x[a:a + n] * np.hanning(n)
        f = 440 * 2 ** ((p - 69) / 12)
        v = float(20 * np.log10(abs((seg * np.exp(-2j * np.pi * f * np.arange(n) / self.sr)).sum()) / n + 1e-7))
        if own:
            self._tc[k] = v
        return v

    def onset(self, p, c):
        """(level just after the cell, rise over just before it)"""
        t = self.cell_t(c)
        w = self.win(p)
        now = self.tone(p, t + 0.005)
        return now, now - self.tone(p, t - 0.005 - w)

    def prom(self, p, c):
        """how far the pitch stands above the median of its neighbours 2-5 semitones away (dB): drum hits raise everything"""
        t = self.cell_t(c) + 0.02
        w = self.win(p)
        return self.tone(p, t, w) - float(np.median([self.tone(q2, t, w) for q2 in (p - 5, p - 4, p - 3, p - 2, p + 2, p + 3, p + 4, p + 5)]))

    def heard(self, p, c, rise=8.0, pr=8.0):
        """a NEW note of pitch p starts in cell c (a miss does not mean the note is absent: repeated notes do not rise)"""
        return self.onset(p, c)[1] >= rise and self.prom(p, c) >= pr

    def level(self, p, c, w=0.09):
        """level in the cell, 20 ms in (skips the attack smear of the cell before)"""
        return self.tone(p, self.cell_t(c) + 0.02, w)

    def fine(self, p, c, n=4, step=0.031, w=0.045):
        """n short windows inside one cell: tells a late start, a short blip and a tail apart"""
        t = self.cell_t(c)
        return [self.tone(p, t + k * step, w) for k in range(n)]

    def sustain(self, p, c0, c1):
        """mean level between two cells - for held notes"""
        w = self.win(p)
        ts = np.arange(self.cell_t(c0), max(self.cell_t(c0) + 0.01, self.cell_t(c1) - w), 0.03)
        return float(np.mean([self.tone(p, t, w) for t in ts]))

    def hits(self, c, lo, hi, th=8.0, pr=8.0, floor=-70.0):
        """pitches that newly sound in a cell {p: (level, rise)}; of two neighbouring semitones only the louder.
        Below `floor` dB nothing counts: in a clean passage the leakage of a loud note also rises and stands out."""
        h = {}
        for p in range(lo, hi + 1):
            lv, r = self.onset(p, c)
            if lv >= floor and r >= th and self.prom(p, c) >= pr:
                h[p] = (lv, r)
        for p in sorted(h):
            if p in h and p + 1 in h:
                del h[p if h[p][0] < h[p + 1][0] else p + 1]
        return h

    def peaks(self, c, lo, hi, top=4, w=0.09):
        t = self.cell_t(c) + 0.03
        L = {p: self.tone(p, t, w) for p in range(lo - 1, hi + 2)}
        pk = [(L[p], p) for p in range(lo, hi + 1) if L[p] >= L[p - 1] and L[p] >= L[p + 1]]
        return sorted(pk, reverse=True)[:top]

    # ── drums: band envelopes
    def kk(self, c, ps=(38, 42, 45)):
        """kick ruler: the SMALLEST level of several low pitches. A kick raises all of them, a bass note only one."""
        t = self.cell_t(c) + 0.005
        return min(self.tone(p, t, 0.09) for p in ps)

    def is_kick(self, c, th=-36.0, rise=6.0, ps=(38, 42, 45)):
        return self.kk(c, ps) >= th and self.kk(c, ps) >= self.kk(c - 1, ps) + rise

    def env(self, band):
        lo, hi = BANDS[band] if isinstance(band, str) else band
        if (lo, hi) not in self._env:
            from scipy.signal import butter, sosfiltfilt
            y = sosfiltfilt(butter(4, [lo, hi], btype='band', fs=self.sr, output='sos'), self.x.astype(np.float64)) ** 2
            self._env[(lo, hi)] = np.sqrt(y[:len(y) // 128 * 128].reshape(-1, 128).mean(axis=1))
        return self._env[(lo, hi)]

    def _seg(self, band, t0, t1):
        e = self.env(band)
        f = self.sr / 128.0
        a, b = int(t0 * f), max(int(t0 * f) + 1, int(t1 * f))
        seg = e[max(0, a):max(0, b)]          # before the start or past the end of the recording there is silence, not "no number"
        return (float(seg.mean()) if len(seg) else 0.0) + 1e-9

    def rise(self, band, c):
        """dB the band rises into the cell (5..45 ms after it against 50..10 ms before it)"""
        t = self.cell_t(c)
        return 20 * math.log10(self._seg(band, t + 0.005, t + 0.045) / self._seg(band, t - 0.05, t - 0.01))

    def decay(self, band, c):
        """dB the band falls inside the cell (15..55 ms against 95..125 ms): a kick dies, a bass note stays"""
        t = self.cell_t(c)
        return 20 * math.log10(self._seg(band, t + 0.015, t + 0.055) / self._seg(band, t + 0.095, t + 0.125))

    def hi_cell(self, c, band='hi'):
        """(peak level dB, rise dB inside the cell) of a high band - hats, claps, tambourine, crash"""
        lo, hi = BANDS[band] if isinstance(band, str) else band
        if (lo, hi) not in self._hi:
            from scipy.signal import butter, sosfiltfilt
            y = sosfiltfilt(butter(4, [lo, hi], btype='band', fs=self.sr, output='sos'), self.x.astype(np.float64)) ** 2
            e = np.sqrt(y[:len(y) // 64 * 64].reshape(-1, 64).mean(axis=1))
            k = max(1, int(0.006 * self.sr / 64))
            self._hi[(lo, hi)] = np.convolve(e, np.ones(k) / k, mode='same')
        e = self._hi[(lo, hi)]
        a, b = int((self.cell_t(c) - 0.015) * self.sr / 64), int((self.cell_t(c + 1) - 0.015) * self.sr / 64)
        seg = e[max(a, 0):b]
        if len(seg) == 0:
            return -99.0, 0.0
        pk = seg.max()
        i = int(seg.argmax())
        pre = seg[:max(1, i)].min() if i > 0 else seg[0]
        return 20 * math.log10(pk + 1e-9), 20 * math.log10((pk + 1e-9) / (pre + 1e-9))

    # ── whole bars
    def barvec(self, bar, lo=36, hi=96, steps=12, spec=None, t0=None):
        S = (spec or self.spec)['S']
        fr = float((spec or self.spec)['sr']) / HOP
        t0 = self.t0 if t0 is None else t0
        v = []
        for s in range(steps):
            x0 = t0 + (bar - 1) * self.barlen + self.barlen * s / steps
            x1 = x0 + self.barlen / steps
            a, b = int(x0 * fr), max(int(x0 * fr) + 1, int(x1 * fr))
            if b > S.shape[1]:
                return None
            v.append(np.log1p(S[lo - PLO:hi - PLO + 1, a:b].mean(axis=1) * 30))
        v = np.concatenate(v)
        return v / (np.linalg.norm(v) + 1e-9)

    def sim(self, b1, b2, **kw):
        """how alike two bars SOUND (1 = the same). sim(a, b, lo=28, hi=48, steps=16) compares the bass line only."""
        a, b = self.barvec(b1, **kw), self.barvec(b2, **kw)
        return -1.0 if a is None or b is None else float(a @ b)


# ── helpers for fix scripts ─────────────────────────────────────────────────────────────────────────────────────────
def N(c, d, p, v=100):
    return dict(c=c, d=d, p=p, v=v)


def dedupe(ns):
    """one note per (cell, pitch); a note is cut where the same pitch starts again"""
    seen = {}
    for n in sorted(ns, key=lambda n: (n['c'], n['p'], -n['v'], -n['d'])):
        seen.setdefault((n['c'], n['p']), n)
    out = sorted(seen.values(), key=lambda n: (n['p'], n['c']))
    for a, b in zip(out, out[1:]):
        if a['p'] == b['p'] and a['c'] + a['d'] > b['c']:
            a['d'] = max(1, b['c'] - a['c'])
    return sorted(out, key=lambda n: (n['c'], n['p']))


def save_notes(path, tracks):
    """tracks = [(name, [dict(c, d, p, v)])] -> fixed_notes.json, read by `ear.py notes` and by the render step"""
    with open(path, 'w', encoding='utf-8') as f:
        json.dump({'tracks': [{'name': nm, 'notes': [[n['c'], n['d'], n['p'], n['v']] for n in ns]} for nm, ns in tracks]}, f)


def load_notes(path):
    """fixed_notes.json / draft_notes.json -> [(name, [dict(c, d, p, v)])]"""
    with open(path, encoding='utf-8') as f:
        return [(t['name'], [N(*n) for n in t['notes']]) for t in json.load(f)['tracks']]


def is_drums(name):
    return name.lower().startswith(('drum', 'perc'))


def write_midi(song, tracks, path, title='', key=(0, 0), tpq=480):
    """tracks = [(name, GM program or None for drums, channel, [dict(c, d, p, v)])] -> a MIDI on the song's fixed tempo.
    Cells keep their swing. With "pickup_beats" in song.json bar 1 of the MIDI is the pickup bar (notes with negative cells)."""
    pick = song.num if song.cfg.get('pickup_beats') else 0

    def tick(c):
        return int(round((song.cell_beats(c) + pick) * tpq))
    first = min([n['c'] for _, _, _, ns in tracks for n in ns] or [0])
    if tick(first) < 0:
        raise SystemExit('a note sits %d cells before bar 1%s: MIDI cannot start before time 0. Set "pickup_beats" in song.json (one bar goes in front) '
                         'or leave out what comes more than a bar early' % (-first, ' and song.json has no "pickup_beats"' if not pick else ''))
    out = {'tpq': tpq, 'tempos': [(0, int(round(6e7 / song.bpm)))], 'timesigs': [(0, song.num, 4)], 'keysigs': [(0, key[0], key[1])],
           'tracks': [{'name': title, 'notes': [], 'other': []}]}
    for name, prog, ch, ns in tracks:
        tr = {'name': name, 'notes': [], 'other': [] if prog is None else [(0, bytes([0xC0 | ch, prog]))]}
        for n in ns:
            a, b = tick(n['c']), tick(n['c'] + n['d'])
            tr['notes'].append({'t': a, 'd': 60 if ch == 9 else max(30, b - a - 10), 'p': n['p'], 'v': n['v'], 'ch': ch})
        out['tracks'].append(tr)
    midi_io.save(path, out)


# ── commands ────────────────────────────────────────────────────────────────────────────────────────────────────────
def _row(vals, fmt='%4.0f', floor=None):
    return ''.join((fmt % v) if floor is None or v >= floor else ' ' * (len(fmt % 0) - 1) + '.' for v in vals)


def cmd_prep(S, a):
    d = S.prep()
    print('prep: %d frames, %.2f s, %d Hz -> spec.npz' % (d['S'].shape[1], d['S'].shape[1] * HOP / d['sr'], d['sr']))


def midi_offset(m):
    """seconds by which the transcriber says its MIDI starts late (`bar_offset=` in a text event), or None"""
    import re
    off = None
    for t in m['tracks']:
        for _, raw in t.get('other', []):
            g = re.search(rb'bar_offset=([0-9.]+)', raw)
            if g:
                off = float(g.group(1))
    return off


def midi_tempo(m):
    """(the tempo the transcription spends most time in, how many tempos it writes): a tempo map that wobbles around the real
    tempo has the real tempo as its median, not as its first value"""
    f = midi_io.tick_to_sec(m)
    tp = sorted(set(m['tempos'])) or [(0, 500000)]
    end = max([n['t'] + n['d'] for t in m['tracks'] for n in t['notes']] + [tp[-1][0] + 1])
    seg = sorted((6e7 / u, f(tp[i + 1][0] if i + 1 < len(tp) else end) - f(t)) for i, (t, u) in enumerate(tp))
    acc, half = 0.0, sum(x for _, x in seg) / 2
    for bpm, x in seg:
        acc += x
        if acc >= half:
            return bpm, len(tp)


def _comb(fl, ff, total, bpms, x0=0.0, x1=None):
    """16th grids by how much onset energy they collect between x0 and x1: sorted [(score, bpm, phase in s)]"""
    n = len(fl)
    x1 = total - 0.1 if x1 is None else x1
    out = []
    for bpm in bpms:
        step = 60.0 / bpm / 4
        for ph in np.arange(0, step, 0.004):
            idx = (np.arange(x0 + (ph - x0) % step, x1, step) * ff).astype(int)
            if len(idx):
                out.append((float((fl[idx] + fl[np.minimum(idx + 1, n - 1)]).mean()), float(bpm), float(ph)))
    return sorted(out, reverse=True)


def _lags(S, most=5.0, x0=None, x1=None):
    """how late the MIDI is against the audio by pitch content: sorted [(likeness, lag in s)], audio = MIDI + lag"""
    Sp = S.spec['S']
    fr = S.fr
    L = np.log1p(Sp * 30.0)
    L = np.maximum(L - L.mean(axis=0, keepdims=True), 0)
    m = S.midi[0]
    f = midi_io.tick_to_sec(m)
    nfr = Sp.shape[1]
    R = np.zeros((PHI - PLO + 1, nfr), np.float32)
    for tr in m['tracks']:
        for n in tr['notes']:
            if n['ch'] == 9 or not (PLO <= n['p'] <= PHI):
                continue
            a = int(f(n['t']) * fr)
            b = max(a + 1, int(f(n['t'] + n['d']) * fr))
            if a < nfr:
                R[n['p'] - PLO, a:min(b, nfr)] = 1.0
                for h, w in ((12, .5), (19, .3), (24, .25)):
                    if n['p'] + h <= PHI:
                        R[n['p'] + h - PLO, a:min(b, nfr)] += w
    ml = int(most * fr)
    x0 = ml if x0 is None else x0
    x1 = nfr - ml if x1 is None else x1
    Rs = R[:, x0:x1]
    if x1 - x0 < 8 or Rs.sum() < 50:
        return []
    nr = np.linalg.norm(Rs) + 1e-9
    out = []
    for lag in range(-ml, ml + 1):
        if x0 + lag < 0 or x1 + lag > nfr:
            continue
        Ls = L[:, x0 + lag:x1 + lag]
        out.append((float((Ls * Rs).sum() / (np.linalg.norm(Ls) + 1e-9) / nr), lag / fr))
    return sorted(out, reverse=True)


def _change(L, fr, t, w, lo, hi):
    """how much the sound changes at time t: 1 - likeness of the w seconds before and the w seconds after (pitches lo..hi)"""
    a, b, c = int((t - w) * fr), int(t * fr), int((t + w) * fr)
    if a < 0 or c > L.shape[1] or b <= a or c <= b:
        return None
    u, v = L[lo - PLO:hi - PLO + 1, a:b].mean(axis=1), L[lo - PLO:hi - PLO + 1, b:c].mean(axis=1)
    return 1.0 - float(u @ v / (np.linalg.norm(u) * np.linalg.norm(v) + 1e-9))


def measure_grid(S, bpm=None, span=3.0):
    """The grid of the recording, measured: one tempo, the beat, beat 1 of the bar, and how late the MIDI is.
    -> dict(bpm, t0, shift, sure, notes=[what to tell the user], and the evidence it was decided on)
    tempo   the 16th grid that collects the most onset energy, searched around the tempo the transcription spends most time in
    beat    the strongest of the four 16th positions; when two are level, also where the harmony changes and where notes start
    beat 1  where the sound changes most from the bar before to the bar after, from beat to beat, and where held notes start
    shift   what the transcriber wrote into the MIDI, else measured by pitch content"""
    d = S.spec
    ff = float(d['sr']) / 256.0
    fl = d['flux'].astype(np.float64)
    fl = fl / (np.percentile(fl, 99.5) + 1e-9)
    n = len(fl)
    total = n / ff
    m = S.midi[0]
    num = S.num
    G = dict(notes=[], sure=True)
    prior, G['tempos'] = midi_tempo(m)
    G['prior'] = prior

    def search(c):
        best = _comb(fl, ff, total, np.arange(c - span, c + span + 0.005, 0.01))
        sc, b, ph = best[0]
        r = float(round(b))                            # a round tempo the measurement cannot tell from the best one is the likelier one
        if r != round(b, 2) and total * abs(b - r) / b < 0.15 * 60.0 / b / 4:
            rs, _, rp = _comb(fl, ff, total, [r])[0]
            if rs >= 0.97 * sc:
                sc, b, ph = rs, r, rp
        return sc, b, ph, float(np.percentile([x[0] for x in best], 50))
    sc, b, ph, edge = search(bpm or prior)
    off = midi_offset(m)
    f = midi_io.tick_to_sec(m)
    lags = _lags(S)
    G['lag'] = lags[0][1] if lags else None
    if off is not None:
        shift = -off
        if lags and abs(lags[0][1] + off) > 0.12:
            G['notes'].append('the MIDI says it starts %.3f s late, pitch content says %.3f s: check with `offset`' % (off, -lags[0][1]))
    else:
        shift = 0.0
        if lags and abs(lags[0][1]) > 0.06:            # pitch content is right to about 50 ms; the transcribed onsets on the audible ones do the rest
            ts = np.array(sorted({round(f(x['t']), 4) for t in m['tracks'] for x in t['notes']}))
            fine = []
            for dl in np.arange(-0.08, 0.081, 0.004):
                i = ((ts + lags[0][1] + dl) * ff).astype(int)
                i = i[(i >= 0) & (i < n - 1)]
                fine.append((float((fl[i] + fl[i + 1]).mean()) if len(i) else 0.0, dl))
            shift = lags[0][1] + max(fine)[1]
            G['notes'].append('the MIDI does not say how late it starts: measured %+.3f s (pitch content, then note starts on audible onsets)' % shift)
    # The grid must hold the rhythm the transcription writes. Where it sits against the grid says nothing (a transcription half a
    # 16th late looks the same); how close its note starts follow each other does: when most of the gaps are shorter than a 16th,
    # the transcriber counted the beat at half speed. (Of 95 songs one had 95 % such gaps; the next had 46 % and was not at half speed.)
    ts = sorted({round(f(x['t']), 3) for t in m['tracks'] for x in t['notes']})
    gaps = np.diff([t for i, t in enumerate(ts) if i == 0 or t - ts[i - 1] >= 0.012])
    for _ in range(2):
        short = float((gaps < 0.75 * 60.0 / b / 4).mean()) if len(gaps) >= 50 else 0.0
        if short >= 0.6 and not bpm:
            was = b
            sc, b, ph, edge = search(2 * b)
            G['notes'].append('%.0f %% of the gaps between transcribed note starts are shorter than a 16th of %.2f BPM: the beat was counted at half speed, the grid runs at %.2f BPM' % (
                100 * short, was, b))
        elif short >= 0.3:
            G['notes'].append('%.0f %% of the gaps between transcribed note starts are shorter than a 16th: those notes share a cell with their neighbour. '
                              'If the song is counted twice as fast, `grid --bpm %.0f --write`' % (100 * short, 2 * b))
            break
    b = round(b, 2)
    beat = 60.0 / b
    step = beat / 4
    G['clear'] = sc / (edge + 1e-9)                    # how far the best grid stands above an average one
    blocks = []
    for s0 in np.arange(0, total - 10, 20.0):
        p = _comb(fl, ff, total, [b], s0, min(total - 0.1, s0 + 20))
        if p:
            blocks.append(((p[0][2] - ph + step / 2) % step) - step / 2)
    G['blocks'] = blocks
    if blocks and max(abs(x) for x in blocks) > 0.3 * step:
        G['sure'] = False
        G['notes'].append('the beat moves against a fixed tempo (by %s ms per 20 s block): rubato or a tempo change - a fixed grid fits only part of this song' %
                          ' '.join('%+.0f' % (1000 * x) for x in blocks))

    def at(t, key):
        i = int(t * ff)
        return float(d[key][max(0, i - 1):i + 3].max()) if 0 <= i and i + 3 < n else 0.0
    on = [(f(x['t']) + shift, f(x['t'] + x['d']) - f(x['t']), x['ch'] == 9) for t in m['tracks'] for x in t['notes']]
    L = np.log1p(d['S'] * 30.0)
    fr = S.fr
    norm = lambda v: [x / (max(v) + 1e-9) for x in v]      # noqa: E731
    mean = lambda v: float(np.mean(v)) if len(v) else 0.0      # noqa: E731
    # the beat among the four 16th positions
    pos = [ph + k * step for k in range(4)]
    flux = norm([mean([at(t, 'flux') for t in np.arange(p, total - 0.2, beat)]) for p in pos])
    G['beat16'] = dict(flux=flux)
    k16 = int(np.argmax(flux))
    if sorted(flux)[-2] >= 0.97:
        chg = norm([mean([x for x in (_change(L, fr, t, beat / 2, 36, 84) for t in np.arange(p, total - 0.2, beat)) if x is not None]) for p in pos])
        cnt = [0.0] * 4
        for t, _, _ in on:
            x = (t - ph) / step
            if abs(x - round(x)) < 0.35:
                cnt[int(round(x)) % 4] += 1
        cnt = norm(cnt)
        G['beat16'].update(change=chg, notes=cnt)
        k16 = int(np.argmax([flux[k] + chg[k] + cnt[k] for k in range(4)]))
        G['notes'].append('two 16th positions carry the same onset energy (%s): the beat was chosen by where the harmony changes and notes start' %
                          ' '.join('%.0f' % (100 * x) for x in flux))
    half = mean([at(t, 'flux') for t in np.arange(ph + step / 2, total - 0.2, step)]) / (mean([at(t, 'flux') for t in np.arange(ph, total - 0.2, step)]) + 1e-9)
    G['between'] = half
    if half >= 0.8:
        G['sure'] = False
        G['notes'].append('between the 16th positions there is %.0f %% of the onset energy that is on them: the pulse may be twice as fast (`grid --bpm %.0f`), '
                          'or the song swings (`onsets --summary`)' % (100 * half, 2 * b))
    if sorted(flux)[0] > 0.85 or G['clear'] < 1.15:
        G['sure'] = False
        G['notes'].append('no clear beat: the four 16th positions carry %s %% of the onset energy and the best grid stands only %.2f times above an average one' % (
            ' '.join('%.0f' % (100 * x) for x in flux), G['clear']))
    c0 = (pos[k16] + 0.03) % beat - 0.03              # the first beat of the recording (a beat up to 30 ms before the file starts counts)
    # beat 1 among the beats of a bar
    bar, one, held = [], [], [0.0] * num
    for k in range(num):
        ts = np.arange(c0 + k * beat, total - beat, num * beat)
        bar.append(mean([x for x in (_change(L, fr, t, num * beat, 28, 84) for t in ts) if x is not None]))
        one.append(mean([x for x in (_change(L, fr, t, beat, 36, 84) for t in ts) if x is not None]))
    for t, dur, drum in on:
        x = (t - c0) / beat
        if not drum and abs(x - round(x)) < 0.2:
            held[int(round(x)) % num] += dur
    bar, one, held = norm(bar), norm(one), norm(held)
    score = [bar[k] + one[k] + held[k] for k in range(num)]
    k1 = int(np.argmax(score))
    G['beat1'] = dict(bar=bar, beat=one, held=held, score=score)
    G['margin'] = (score[k1] - sorted(score)[-2]) / 3.0 if num > 1 else 1.0
    if G['margin'] < 0.05:
        G['sure'] = False
        near = sorted(range(num), key=lambda k: -score[k])[:2]
        k1 = 0 if 0 in near else k1                    # level: music starts on beat 1 more often than not
        G['notes'].append('beat 1 is not certain (beats %s of the recording score nearly the same): the bar lines may be %d beat%s off' % (
            ' and '.join(str(k + 1) for k in sorted(near)), abs(near[0] - near[1]), 's' if abs(near[0] - near[1]) > 1 else ''))
    G.update(bpm=b, t0=round(c0 + k1 * beat, 3), shift=round(shift, 4), beat0=round(c0, 3))
    # notes before bar 1 are a pickup: the written MIDI needs a bar in front of bar 1 to hold them
    early = min([t for t, _, _ in on] or [G['t0']]) - G['t0']
    G['early'], G['pickup'] = early, 0
    if early < -0.5 * step:
        G['pickup'] = int(min(num, math.ceil(-early / beat - 0.25)))
        if early < -num * beat - 0.5 * step:
            G['sure'] = False
            G['notes'].append('the transcription starts %.2f s before bar 1, more than a bar: notes that early are before the recording begins - check the shift with `offset`' % -early)
    if G['tempos'] == 1:                               # the transcription's own bar lines, in beats from these (a tempo map has no fixed bars)
        G['midi_bar'] = ((shift - G['t0']) / beat + num / 2.0) % num - num / 2.0
    return G


def _grid_report(S, G, wrote):
    num = S.num
    pc = lambda v: ' '.join('%4.0f' % (100 * x) for x in v)      # noqa: E731
    print('tempo   %.2f BPM  (the transcription: %d tempo%s, %.2f for most of the time); the best 16th grid stands %.2f times above an average one' % (
        G['bpm'], G['tempos'], '' if G['tempos'] == 1 else 's', G['prior'], G['clear']))
    print('        per 20 s block the beat sits %s ms from this grid' % ' '.join('%+.0f' % (1000 * x) for x in G['blocks']))
    print('beat    the four 16th positions carry %s %% of the onset energy -> beats at %.3f s + n * %.3f s' % (pc(G['beat16']['flux']), G['beat0'], 60.0 / G['bpm']))
    for k in ('change', 'notes'):
        if k in G['beat16']:
            print('        %-7s %s' % ('harmony' if k == 'change' else k, pc(G['beat16'][k])))
    print('beat 1  beat     %s    counted from the first beat in the recording' % ' '.join('%4d' % (k + 1) for k in range(num)))
    for k, what in (('bar', 'how much the sound changes from the bar before to the bar after'), ('beat', 'from the beat before to the beat after'),
                    ('held', 'how long the transcribed notes that start there are held')):
        print('        %-7s  %s    %s' % (k, pc(G['beat1'][k]), what))
    print('        -> bar 1 starts at %.3f s (margin %.2f)%s' % (G['t0'], G['margin'], '' if 'midi_bar' not in G else
          '; the transcription draws the same bar lines' if abs(G['midi_bar']) <= 0.3 else
          '; the transcription draws its bar lines %.1f beats %s' % (abs(G['midi_bar']), 'later' if G['midi_bar'] > 0 else 'earlier')))
    if G.get('pickup'):
        print('pickup  the transcription starts %.2f s before bar 1 -> "pickup_beats": %d (the written MIDI gets a bar in front for it)' % (-G['early'], G['pickup']))
    print('shift   %+.4f s  (%s; pitch content says %s)' % (G['shift'], 'written in the MIDI' if midi_offset(S.midi[0]) is not None else 'measured' if G['shift'] else 'none',
                                                         '%+.3f' % G['lag'] if G['lag'] is not None else 'nothing'))
    for x in G['notes']:
        print('! ' + x)
    print('-> song.json: bpm %s, t0 %s, shift %s%s' % (G['bpm'], G['t0'], G['shift'], '  (written; before: bpm %s, t0 %s, shift %s)' % wrote if wrote else
                                                    '  (not written: --write stores it; song.json has bpm %s, t0 %s, shift %s)' % (S.cfg['bpm'], S.cfg.get('t0', 0.0), S.cfg.get('shift', 0.0))))


def _write_grid(S, G):
    p = os.path.join(S.folder, 'song.json')
    before = (S.cfg['bpm'], S.cfg.get('t0', 0.0), S.cfg.get('shift', 0.0))
    cfg = dict(S.cfg, bpm=G['bpm'], t0=G['t0'], shift=G['shift'])
    if G.get('pickup'):
        cfg['pickup_beats'] = G['pickup']
    with open(p, 'w', encoding='utf-8') as f:
        json.dump(cfg, f, ensure_ascii=False)
    return before


def set_pickup(S, beats):
    """record in song.json that notes come before bar 1, so every written MIDI, `trace`, `spec` and `check` count the bar in front"""
    S.cfg['pickup_beats'] = beats
    with open(os.path.join(S.folder, 'song.json'), 'w', encoding='utf-8') as f:
        json.dump(S.cfg, f, ensure_ascii=False)


def cmd_start(a):
    """song.json (tempo, beat 1 and the MIDI's start offset measured from the audio, the meter from the MIDI), a track summary, and the spectrogram"""
    folder = os.path.abspath(a.folder)
    c = [a.mid] if a.mid else sorted(glob.glob(os.path.join(folder, '*.mid')))
    if len(c) != 1:
        raise SystemExit('%d .mid files: pass --mid' % len(c))
    mid = c[0] if os.path.exists(c[0]) else os.path.join(folder, c[0])
    m = midi_io.load(mid)
    bpm = round(6e7 / m['tempos'][0][1], 2) if m['tempos'] else 120.0
    num, den = m['timesigs'][0][1:3] if m['timesigs'] else (4, 4)
    num = num * 4 // den if num * 4 % den == 0 and num * 4 >= den else num      # beats are quarter notes: 6/8 is 3 of them
    off = midi_offset(m) or 0.0          # some transcribers write how late their MIDI starts
    barlen = num * 60.0 / bpm
    p = os.path.join(folder, 'song.json')
    new = not os.path.exists(p)
    if new:
        cfg = {'title': a.title or os.path.basename(folder), 'bpm': bpm, 'num': num, 't0': round(max(0.0, barlen - off), 3) if off else 0.0,
               'shift': -off, 'mid': os.path.basename(mid)}
        with open(p, 'w', encoding='utf-8') as f:
            json.dump(cfg, f, ensure_ascii=False)
    print('MIDI: %d tempo changes, first %.2f BPM, %d/%d, bar_offset %.4f s (one bar = %.4f s)' % (
        len(set(m['tempos'])), bpm, *(m['timesigs'][0][1:3] if m['timesigs'] else (4, 4)), off, barlen))
    f = midi_io.tick_to_sec(m)
    for i, t in enumerate(m['tracks']):
        ns = t.get('notes', [])
        if ns:
            print('  [%d] %-28s %5d notes  %s..%s  %.1f..%.1f s%s' % (i, t.get('name'), len(ns), nn(min(n['p'] for n in ns)), nn(max(n['p'] for n in ns)),
                                                                   f(min(n['t'] for n in ns)), f(max(n['t'] for n in ns)), '  (drums)' if ns[0]['ch'] == 9 else ''))
    S = Song(folder, a.mid)
    cmd_prep(S, a)
    if new and not a.as_written:
        print('grid measured from the recording (`grid` shows this again, `tempo`, `offset` and `onsets` the detail):')
        G = measure_grid(S)
        _grid_report(S, G, _write_grid(S, G))
    else:
        with open(p, encoding='utf-8') as f:
            print('song.json %s: %s' % ('as the MIDI states it' if new else 'kept as it was (`grid --write` measures it again)', json.load(f)))


def cmd_grid(S, a):
    """the grid measured from the recording: one tempo, the beat, beat 1 of the bar and how late the MIDI starts, each with what it
    was decided on. --write stores bpm, t0 and shift in song.json. Lines with ! say what the measurement could not decide: check
    those with `tempo`, `onsets --summary` and `form` before any note"""
    G = measure_grid(S, a.bpm, a.span)
    _grid_report(S, G, _write_grid(S, G) if a.write else None)


def check_grid(S):
    """song.json's grid against the recording -> [what is off]. On a grid that is off every measurement looks at the wrong moment."""
    G = measure_grid(S, S.bpm, 1.5)
    step = 60.0 / G['bpm'] / 4
    out = []
    if abs(G['bpm'] - S.bpm) > 0.04:
        out.append('song.json says %.2f BPM, the recording fits %.2f: by the end the grid is %.0f ms off' % (S.bpm, G['bpm'], 1000 * abs(S.beat - 60.0 / G['bpm']) * S.total / S.beat))
    e = ((S.t0 - G['beat0'] + 2 * step) % (4 * step)) - 2 * step
    if abs(e) > 0.25 * step:
        out.append('t0 %.3f s is %.0f ms %s a beat of the recording (a 16th is %.0f ms): beats at %.3f s + n * %.3f s' % (
            S.t0, 1000 * abs(e), 'after' if e > 0 else 'before', 1000 * step, G['beat0'], 4 * step))
    elif G['margin'] >= 0.15 and round((S.t0 - G['t0']) / (4 * step)) % S.num:
        out.append('beat 1: the recording suggests bar lines %d beat(s) from song.json\'s (bar 1 at %.3f s, margin %.2f)' % (round((G['t0'] - S.t0) / (4 * step)) % S.num, G['t0'], G['margin']))
    if abs(S.shift - G['shift']) > 2 * step:
        out.append('shift %+.3f s, measured %+.3f s: the transcribed notes may land in the wrong cells' % (S.shift, G['shift']))
    return out + [x for x in G['notes'] if x.startswith(('the beat moves', 'no clear beat'))]


def cmd_tempo(S, a):
    """tempo and beat phase straight from the audio, and which beat is beat 1 (kick on 1 and 3, snare/clap on 2 and 4)"""
    d = S.spec
    ff = float(d['sr']) / 256.0
    fl = d['flux'].astype(np.float64)
    fl = fl / (np.percentile(fl, 99.5) + 1e-9)
    n = len(fl)
    T = n / ff
    best = _comb(fl, ff, T, np.arange((a.bpm or S.bpm) - a.span, (a.bpm or S.bpm) + a.span + 0.005, 0.01))
    print('tempo candidates (score, bpm, phase of the 16th grid in s):')
    seen = []
    for sc, bpm, ph in best:
        if all(abs(bpm - b) > 0.04 for b in seen):
            seen.append(bpm)
            print('  %.4f  %.2f  %.3f' % (sc, bpm, ph))
        if len(seen) >= 5:
            break
    sc, bpm, ph = best[0]
    beat = 60.0 / bpm

    def at(t, key):
        i = int(t * ff)
        return float(d[key][max(0, i - 1):i + 3].max()) if i + 3 < n else 0.0
    cand = [ph + k * beat / 4 for k in range(4)]
    tot = [np.mean([at(t, 'flux') for t in np.arange(c, T - 0.2, beat)]) for c in cand]
    c0 = cand[int(np.argmax(tot))] % beat
    print('best: %.2f BPM, beat phase %.3f s (strength of the four 16th phases: %s - two equal peaks mean the phase may be an 8th off)'
          % (bpm, c0, ' '.join('%.0f' % (100 * x / (max(tot) + 1e-9)) for x in tot)))
    nb = int((T - c0) / beat)
    nm = S.num
    for lab, b0, b1 in [('whole', 0, nb)] + [('%d-%d s' % (s0, s0 + 30), int(s0 / beat), int((s0 + 30) / beat)) for s0 in range(0, int(T), 30)]:
        rows = []
        for key in ('lowflux', 'midflux', 'hiflux'):
            v = [np.mean([at(c0 + k * beat, key) for k in range(b0, min(b1, nb)) if k % nm == r] or [0]) for r in range(nm)]
            rows.append(' '.join('%3.0f' % (100 * x / (max(v) + 1e-9)) for x in v))
        print('  %-10s kick band %s | snare band %s | highs %s   (beats 0..%d counted from the phase)' % (lab, rows[0], rows[1], rows[2], nm - 1))
    print('-> song.json: bpm %.2f, t0 = %.3f + k * %.3f so that the kick beat is beat 1 of a bar' % (bpm, c0, beat))


def cmd_offset(S, a):
    """how late the MIDI is against the audio, by pitch content: audio = MIDI + lag. Whole song and per 20 s."""
    fr = S.fr
    nfr = S.spec['S'].shape[1]
    ml = int(a.max * fr)
    print('whole: ', ['%+.3fs(%.3f)' % (lag, c) for c, lag in _lags(S, a.max)[:5]])
    seg = int(20 * fr)
    for s0 in range(ml, nfr - ml - seg // 2, seg):
        e = min(s0 + seg, nfr - ml)
        best = _lags(S, a.max, s0, e)
        if best:
            print('  %5.1f-%5.1f s: ' % (s0 / fr, e / fr), ['%+.3fs(%.3f)' % (lag, c) for c, lag in best[:3]])
    print('-> song.json "shift" = the lag (the same in every block: the MIDI is only late; different per block: it drifts)')


def cmd_form(S, a):
    """bars that sound alike (repeats) and how many notes each transcription track has per bar"""
    nb = S.nbars - 1
    vec, loud = [], []
    for bar in range(1, nb + 1):
        v = S.barvec(bar, steps=8)
        if v is None:
            nb = bar - 1
            break
        vec.append(v)
        fr = S.fr
        a0, b0 = int(S.bar_t(bar) * fr), int(S.bar_t(bar + 1) * fr)
        loud.append(float(np.log1p(S.spec['S'][36 - PLO:96 - PLO + 1, a0:b0] * 30).mean()))
    sim = np.array(vec) @ np.array(vec).T
    m = S.midi[0]
    names = [(i, tr['name']) for i, tr in enumerate(m['tracks']) if tr['notes']]
    alln = S.notes + S.drums
    print('%d bars; tracks: %s' % (nb, '  '.join('[%d]%s' % x for x in names)))
    print('bar   sec   level | notes per track ' + ' '.join('%3d' % i for i, _ in names) + ' | bars that sound alike (above %.2f, closest first)' % a.th)
    for bar in range(1, nb + 1):
        t0, t1 = S.bar_t(bar), S.bar_t(bar + 1)
        cnt = [sum(1 for n in alln if n['tr'] == i and t0 - 0.03 <= n['t'] < t1 - 0.03) for i, _ in names]
        order = np.argsort(-sim[bar - 1])
        like = [(int(o) + 1, sim[bar - 1, o]) for o in order if o != bar - 1 and sim[bar - 1, o] >= a.th][:7]
        print('m%-3d %6.2f %5.2f | %s | %s' % (bar, t0, loud[bar - 1], ' '.join('%3s' % (c if c else '.') for c in cnt), ' '.join('m%d(%.2f)' % x for x in like)))


def cmd_onsets(S, a):
    """how far the hits in the AUDIO sit from the grid (ms). Odd cells late by the same amount = swing; all off = t0 is off."""
    from scipy.signal import butter, sosfiltfilt
    y = sosfiltfilt(butter(4, [a.lo, a.hi], btype='band', fs=S.sr, output='sos'), S.x.astype(np.float64)) ** 2
    H = 64
    e = np.sqrt(y[:len(y) // H * H].reshape(-1, H).mean(axis=1))
    k = int(0.012 * S.sr / H)
    e = np.convolve(e, np.ones(k) / k, mode='same')
    d = np.maximum(0, e[4:] - e[:-4])
    x0 = max(2, int(S.cell_t(S.at(a.bar, 0)) * S.sr / H) - 10)
    x1 = int(S.cell_t(S.at(a.bar + a.n, 0)) * S.sr / H)
    seg = d[x0:x1]
    th = 0.25 * seg.max()
    by = collections.defaultdict(list)
    for i in range(2, len(seg) - 2):
        if seg[i] >= th and seg[i] == seg[max(0, i - 8):i + 9].max():
            t = (x0 + i + 2) * H / S.sr
            c = S.cell(t)
            by[c % 4].append((t - S.cell_t(c)) * 1000)
            if not a.summary:
                print('m%-2d cell %-2d  %+4.0f ms   strength %.2f' % (S.bar_of(c), c % S.cpb, (t - S.cell_t(c)) * 1000, seg[i] / seg.max()))
    print('median offset by position in the beat: ' + '  '.join('cell%%4=%d: %+.0f ms (%d)' % (k, float(np.median(v)), len(v)) for k, v in sorted(by.items())))


def cmd_tracks(S, a):
    m = S.midi[0]
    print('tpq', m['tpq'], 'tempos', [(t, round(6e7 / us, 2)) for t, us in m['tempos'][:6]], '(%d)' % len(m['tempos']), 'timesig', m['timesigs'][:3])
    for i, tr in enumerate(m['tracks']):
        ns = [n for n in S.notes + S.drums if n['tr'] == i]
        if ns:
            print('  [%d] %-28s %5d notes  %s..%s  %.1f..%.1f s%s' % (i, tr['name'], len(ns), nn(min(n['p'] for n in ns)), nn(max(n['p'] for n in ns)),
                                                                   min(n['t'] for n in ns), max(n['t'] for n in ns), '  (drums)' if ns[0]['ch'] == 9 else ''))


def _show(S, ns, bars, tag):
    for bar in bars:
        by = {}
        for n in ns:
            if S.bar_of(n['c']) == bar:
                by.setdefault(n['c'] % S.cpb, []).append(n)
        print('m%-2d ' % bar + '  '.join('%d:%s' % (c, '+'.join('%s/%d%s' % (nn(n['p']), n['d'], tag(n)) for n in sorted(v, key=lambda n: -n['p']))) for c, v in sorted(by.items())))


def cmd_dump(S, a):
    """the transcription per bar: cell:pitch/length, tagged with its track"""
    trs = [int(x) for x in a.tracks.split(',')] if a.tracks else None
    _show(S, [S.q(n) for n in S.notes if a.lo <= n['p'] <= a.hi and (trs is None or n['tr'] in trs)], bars_of(a.bars), lambda n: '[%d]' % n['tr'])


def cmd_drums(S, a):
    """the transcribed drums, one column per cell (K kick, S snare, p clap, h/o hats, C crash, R ride, else the number)"""
    by = collections.defaultdict(set)
    for n in S.drums:
        x = S.q(n)
        by[x['c']].add(DRUM.get(x['p'], str(x['p'])))
    for bar in bars_of(a.bars):
        print('m%-2d ' % bar + ' '.join('%-3s' % (''.join(sorted(by.get(S.at(bar, c), []))) or '.') for c in range(S.cpb)))


def cmd_hear(S, a):
    """pitches that newly sound in each cell against the transcription: = also transcribed there (+-1 cell), ? not transcribed,
    h a pitch an octave / twelfth / two octaves below starts with it (may be an overtone). Then what only the transcription has."""
    Q = [S.q(n) for n in S.notes]
    for bar in bars_of(a.bars):
        tr = {}
        for n in Q:
            if S.bar_of(n['c']) == bar and a.lo <= n['p'] <= a.hi:
                tr.setdefault(n['c'] % S.cpb, set()).add(n['p'])
        seen, out = set(), []
        for c in range(S.cpb):
            h = S.hits(S.at(bar, c), a.lo, a.hi, a.th, a.pr, a.floor)
            row = []
            for p in sorted(h, reverse=True):
                lv = h[p][0]
                intr = any(p in tr.get(cc, ()) for cc in (c - 1, c, c + 1))
                if intr:
                    seen.update((cc, p) for cc in (c - 1, c, c + 1))
                harm = any(q2 in h and h[q2][0] > lv - 3 for q2 in (p - 12, p - 19, p - 24))
                row.append('%s%s%.0f' % (nn(p), '=' if intr else ('h' if harm else '?'), lv))
            if row:
                out.append('%d:%s' % (c, ' '.join(row)))
        print('m%-2d ' % bar + '  '.join(out))
        only = ['%d:%s' % (c, nn(p)) for c in sorted(tr) for p in sorted(tr[c], reverse=True) if (c, p) not in seen]
        if only:
            print('     only in the transcription: ' + ' '.join(only))


def cmd_peaks(S, a):
    """the loudest pitches of each cell - never judge high notes from a picture, read them here"""
    for b in bars_of(a.bars):
        print('m%d' % b)
        for c in range(S.cpb):
            print('  %2d  ' % c + '  '.join('%-4s%4.0f' % (nn(p), l) for l, p in S.peaks(S.at(b, c), a.lo, a.hi, a.top)))


def cmd_level(S, a):
    """level of given pitches in given cells of given bars"""
    for bar in bars_of(a.bars):
        for c in bars_of(a.cells):
            print('m%d c%-2d ' % (bar, c) + '  '.join('%s %4.0f' % (nn(p), S.level(p, S.at(bar, c))) for p in [pitch(x) for x in a.pitches.split(',')]))


def cmd_fine(S, a):
    """four 45 ms windows inside each cell (31 ms apart): a note that starts late, a 30 ms blip, a tail of the cell before"""
    ps = [pitch(x) for x in a.pitches.split(',')]
    for c in range(a.c0, min(S.cpb, a.c0 + a.n)):
        print('%2d ' % c + '   '.join('%s: ' % nn(p) + ' '.join('%4.0f' % v for v in S.fine(p, S.at(a.bar, c))) for p in ps))


def cmd_sustain(S, a):
    """one pitch cell by cell: level and rise. A long note chopped into 16ths shows a steady level and no rise."""
    for bar in bars_of(a.bars):
        for p in [pitch(x) for x in a.pitches.split(',')]:
            r = [S.onset(p, S.at(bar, c)) for c in range(S.cpb)]
            print('m%d %-4s level ' % (bar, nn(p)) + ' '.join('%4.0f' % x for x, _ in r))
            print('         rise  ' + ' '.join('%4.0f' % y for _, y in r))


def cmd_ghost(S, a):
    """level of every transcribed note where it is written; lists the quiet ones (candidates for notes that are not there)"""
    H = collections.Counter()
    out = {}
    for n in S.notes:
        m = S.q(n)
        if not (a.lo <= m['p'] <= a.hi):
            continue
        t = S.cell_t(m['c'])
        L = max(S.tone(m['p'], t + 0.02, 0.09), S.tone(m['p'], t + 0.05, 0.09))
        H[int(L // 5) * 5] += 1
        if L < a.th:
            out.setdefault(S.bar_of(m['c']), []).append('%d:%s(%.0f)' % (m['c'] % S.cpb, nn(m['p']), L))
    print('histogram (dB: notes):', sorted(H.items()))
    for b in sorted(out):
        print('m%d  ' % b + '  '.join(out[b]))


def cmd_low(S, a):
    """bass table: per cell the level of each low pitch, the kick flag and what the transcription has there.
    A diagonal of loudest values falling cell by cell = a gliding (808) bass. All rows up at once = kick."""
    ps = [pitch(x) for x in a.pitches.split(',')] if a.pitches else list(range(a.lo, a.hi + 1))
    T = {}
    for n in S.notes:
        m = S.q(n)
        if m['p'] <= a.max:
            T.setdefault(m['c'], []).append(m)
    for bar in bars_of(a.bars):
        print('m%-4d  ' % bar + ''.join('%4d' % c for c in range(S.cpb)))
        print('  kick ' + ''.join('   K' if S.is_kick(S.at(bar, c), a.kick_th, a.kick_rise) else '   .' for c in range(S.cpb)))
        for p in ps:
            row = [S.level(p, S.at(bar, c)) for c in range(S.cpb)]
            if max(row) >= a.floor + 6:
                print('  %-4s ' % nn(p) + _row(row, floor=a.floor))
        print('  midi ' + '  '.join('%d:%s' % (c, '+'.join('%s/%d' % (nn(n['p']), n['d']) for n in T[S.at(bar, c)])) for c in range(S.cpb) if S.at(bar, c) in T))


def cmd_kick(S, a):
    """kick ruler per cell (smallest of D2, F#2, A2 by default) next to the transcribed kicks - calibrate on bars that have them"""
    ps = tuple(pitch(x) for x in a.pitches.split(','))
    tk = collections.defaultdict(list)
    for n in S.drums:
        x = S.q(n)
        if x['p'] in (35, 36):
            tk[S.bar_of(x['c'])].append(x['c'] % S.cpb)
    for b in bars_of(a.bars):
        v = [S.kk(S.at(b, c), ps) for c in range(S.cpb)]
        print('m%-2d' % b, _row(v), ' -> kick', [c for c in range(S.cpb) if S.is_kick(S.at(b, c), a.th, a.rise, ps)], ' midi', sorted(tk.get(b, [])))


def cmd_hi(S, a):
    """peak level and rise of a high band per cell (7-14 kHz): claps on 2 and 4, 8th or 16th hats, crash with a tail"""
    band = tuple(float(x) for x in a.band.split('-')) if a.band else 'hi'
    for bar in bars_of(a.bars):
        vs = [S.hi_cell(S.at(bar, c), band) for c in range(S.cpb)]
        print('m%-2d level %s' % (bar, _row([v[0] for v in vs])))
        print('    rise  %s' % _row([v[1] for v in vs]))


def cmd_bands(S, a):
    """rise (dB) of every band per cell, averaged over bars of the same form given as 1,3,5 groups: which band follows
    the kick, which the snare in THIS song (dense guitars hide the snare band, a bass line sits in one kick band). --fall adds how far the band
    drops again inside the cell: a drum rises AND falls, a chord or bass note that comes in only rises"""
    names = list(BANDS) + [tuple(float(x) for x in b.split('-')) for b in (a.band or [])]
    rows = [('', S.rise)] + ([(' fall', S.decay)] if a.fall else [])
    for g in a.groups:
        bars = bars_of(g)
        print(g)
        for k in names:
            for tag, f in rows:
                v = [float(np.mean([f(k, S.at(b, c)) for b in bars])) for c in range(S.cpb)]
                print('  %-14s' % ((k if isinstance(k, str) else '%g-%g' % k) + tag), _row(v, '%3.0f', 4))


def cmd_draft(S, a):
    """a first correction of the whole song, calibrated on the song itself. The transcribed notes teach a model what a note
    looks like in this recording; it adds what it is sure of, removes what is silent or only an overtone, and lists what it
    doubts. Writes draft_notes.json, draft.mid and draft_log.txt (never fixed_notes.json): the start of fix.py, not the end."""
    import draft
    off = check_grid(S)
    D = draft.Draft(S, a.alike)
    D.log[:0] = ['grid: ' + x for x in off]
    if (D.early or D.early_drums) and not S.cfg.get('pickup_beats'):
        beats = int(min(S.num, math.ceil(-min(n['c'] for n in D.early + D.early_drums) / 4.0)))
        set_pickup(S, beats)
        D.log.append('pickup: song.json now has "pickup_beats": %d, so draft.mid starts with a bar for the notes before bar 1' % beats)
    strict = {'careful': 1.3, 'normal': 1.0, 'bold': 0.7}[a.mode]
    notes = D.notes(strict) + D.early
    twice = [k for k, v in collections.Counter((n['c'], n['p']) for n in notes).items() if v > 1]
    D.log += ['double %s written more than once, one kept' % D.where(p, c) for c, p in sorted(twice)]
    notes = dedupe(notes) if a.tracks == 'roles' else notes
    drums = [N(n['c'], 1, n['p'], n['v']) for n in D.drums(strict) + D.early_drums]
    if a.tracks == 'roles':
        parts = [(nm, prog, ch, ns) for (nm, prog, ch), ns in zip((('Lead (melody)', 80, 0), ('Keys (chords)', 4, 1), ('Bass', 33, 2)), draft.roles(S, notes))]
    else:
        names = [t['name'] for t in S.midi[0]['tracks']]
        used = sorted({n['tr'] for n in notes})
        free = [c for c in range(16) if c != 9]
        parts = [(names[t] or 'Track %d' % t, 0, free[i % 15], [n for n in notes if n['tr'] == t]) for i, t in enumerate(used)]
        parts = [('Part ' + nm if is_drums(nm) else nm, *rest) for nm, *rest in parts]
    parts = [(nm, prog, ch, dedupe(ns)) for nm, prog, ch, ns in parts]
    if drums:
        parts.append(('Drums', None, 9, dedupe(drums)))
    out = lambda f: os.path.join(S.folder, f)      # noqa: E731
    save_notes(out('draft_notes.json'), [(nm, ns) for nm, _, _, ns in parts])
    write_midi(S, parts, out('draft.mid'), title='%s (draft)' % S.cfg.get('title', ''))
    with open(out('draft_log.txt'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(D.log + ['', 'NOT DECIDED (left as transcribed, measure these)'] + D.doubt) + '\n')
    groups = len({frozenset([b] + [o for _, o in D.sib[b]]) for b in D.sib if D.sib[b]})
    print('%d bars, %d of them sound like another bar (from %.2f on, %d groups)' % (D.bars, sum(1 for b in D.sib if D.sib[b]), D.alike, groups))
    for k, v in D.stats.items():
        print('  %-9s %s' % (k, '  '.join('%s %s' % x for x in v.items())))
    print('added %d (%d measured, %d only from bars that sound alike), removed %d, %d written twice, %d runs joined, not decided %d' % (
        sum(x.startswith('missed') for x in D.log), sum(x.endswith('vel 78') for x in D.log), sum(x.endswith('vel 64') for x in D.log),
        sum(x.startswith('gone') for x in D.log), len(twice), sum(x.startswith('joined') for x in D.log), len(D.doubt)))
    for nm, _, _, ns in parts:
        print('  %-16s %d' % (nm, len(ns)))
    if off:
        print('! the grid in song.json does not fit the recording: everything below was measured on it. Run `grid` (and `grid --write`), then `draft` again')
    for x in [x for x in D.log if not x.startswith(('missed', 'gone', 'double', 'joined'))] + [x for x in D.doubt if ': ' in x and ' a layer ' not in x and 'in a row' not in x] + [
            t % k for t, w in (('%d bars where a layer may be missing: see draft_log.txt', ' a layer '), ('%d runs of short notes that may be held notes: see draft_log.txt', 'in a row'))
            for k in [sum(w in x for x in D.doubt)] if k]:
        print('! ' + x)
    print('-> draft_notes.json, draft.mid, draft_log.txt')


def cmd_diff(S, a):
    """what one bar has that bars with the same backing do not (or lack): level of each pitch per cell against their median.
    Takes a melody out of a thick mix: the repeated accompaniment cancels. + = louder here, - = quieter here."""
    others = [b for b in bars_of(a.others) if b != a.bar]
    if not others:
        raise SystemExit('name at least one other bar to compare with')
    for c in range(S.cpb):
        row = []
        for p in range(a.lo, a.hi + 1):
            here = S.level(p, S.at(a.bar, c))
            there = float(np.median([S.level(p, S.at(b, c)) for b in others]))
            if abs(here - there) >= a.th and max(here, there) >= a.floor:
                row.append((here - there, p, here))
        row.sort(key=lambda t: -abs(t[0]))
        print('%2d  ' % c + '  '.join('%s%+.0f(%.0f)' % (nn(p), d, h) for d, p, h in row[:a.top]))


def cmd_trace(S, a):
    """where every corrected note comes from, checked one to one against the transcription, and whether the MIDI holds the same
    notes: a note of velocity 100 must be in the transcription, one of 78 or 64 must not be in it at that place"""
    T = load_notes(os.path.join(S.folder, a.file))
    bad = 0
    for kind, src in (('notes', S.notes), ('drums', S.drums)):
        left = collections.Counter((q['c'], q['p']) for q in map(S.q, src))
        total, double_src = sum(left.values()), sum(v - 1 for v in left.values())
        mine = [n for nm, ns in T if is_drums(nm) == (kind == 'drums') for n in ns]
        kept = 0
        loose, double = [], []
        for n in sorted(mine, key=lambda n: -n['v']):
            k = (n['c'], n['p'])
            if n['v'] >= 100:
                if left[k] > 0:
                    left[k] -= 1
                    kept += 1
                else:
                    loose.append(k)
            elif left[k] > 0:
                double.append(k)
        v = collections.Counter(n['v'] for n in mine)
        merged = min(double_src, sum(min(left[k], 1) for k in {(n['c'], n['p']) for n in mine} if left[k]))
        print('%s: transcription %d -> %d   as transcribed %d, measured %d, inferred %d, gone %d%s' % (
            kind, total, len(mine), kept, v[78], v[64], sum(left.values()) - merged, ', written twice and merged %d' % merged if merged else ''))
        for tag, ks in (('velocity 100 but not transcribed there', loose), ('new, although transcribed there', double)):
            if ks:
                bad += len(ks)
                print('  %d %s: %s' % (len(ks), tag, ', '.join('m%d c%d %s' % (S.bar_of(c), c % S.cpb, nn(p)) for c, p in sorted(ks)[:8])))
    if a.midi:
        m = midi_io.load(a.midi if os.path.exists(a.midi) else os.path.join(S.folder, a.midi))
        pick = S.num if S.cfg.get('pickup_beats') else 0
        have = collections.Counter((n['t'], n['p'], n['ch'] == 9) for tr in m['tracks'] for n in tr['notes'])
        want = collections.Counter((int(round((S.cell_beats(n['c']) + pick) * m['tpq'])), n['p'], is_drums(nm)) for nm, ns in T for n in ns)
        bad += sum(((have - want) + (want - have)).values())
        print('MIDI: %d notes, %d only in the MIDI, %d only in %s' % (sum(have.values()), sum((have - want).values()), sum((want - have).values()), a.file))
    print('consistent' if not bad else '%d entries do not add up' % bad)


# role -> score voice, layer, track gain, note velocity (fixed_notes velocity records provenance)
PARTS = {'lead': ('lead', 'Melody', .4, .8), 'keys': ('piano', 'Harmony', .3, .65),
         'bass': ('bass', 'Bass', .5, .8), 'drums': ('kit', 'Drums', .5, .85),
         'bells': ('bells', 'Melody', .375, .8), 'guitar': ('guitar', 'Harmony', .2, .7),
         'pad': ('pad', 'Harmony', .2, .65), 'blip': ('blip', 'Melody', .4, .8),
         'drop': ('drop', 'Bass', .2, .8)}
SPEC_VOICES = {'lead': 'orchard:silk-lead', 'keys': 'orchard:willow-piano', 'bass': 'orchard:finger-bass',
               'drums': 'orchard:gm-kit', 'bells': 'orchard:celesta', 'guitar': 'orchard:drive-guitar',
               'pad': 'orchard:cloud-pad', 'blip': 'orchard:bubble-pluck', 'drop': 'orchard:sub-bass'}


def score_role(name):
    import re
    text = name.lower()
    words = set(re.findall('[a-z]+', text))
    if is_drums(name) or words & {'drum', 'drums', 'kit'}:
        return 'drums'
    for role, aliases in [('drop', {'drop'}), ('blip', {'blip', 'blips'}), ('bells', {'bell', 'bells', 'glockenspiel'}),
                          ('bass', {'bass'}), ('guitar', {'guitar', 'guitars'}), ('pad', {'pad', 'pads'}),
                          ('lead', {'lead', 'melody'})]:
        if words & aliases:
            return role
    return 'bass' if 'bass' in text else 'lead' if text.startswith(('lead', 'melod')) else 'keys'


KIT = {36: (35,), 37: (56, 75, 76, 77), 38: (40,), 41: (43, 64, 66), 45: (47, 61, 63), 48: (50, 60, 62, 65), 42: (44, 54, 69, 70, 82), 49: (52, 55, 57), 51: (53, 59),
       39: (), 46: ()}         # the pieces of synth:score-kit and the General MIDI drums each one stands in for; anything else is a rim click
KIT = {k: piece for piece, more in KIT.items() for k in (piece, *more)}


def score_parts(S, tracks):
    """Route by note onset. song.json score_roles maps exact track names to role:bar lists."""
    rules = S.cfg.get('score_roles', {})
    if not isinstance(rules, dict):
        raise SystemExit('score_roles must be a track -> role -> bars object')
    for name, mapping in rules.items():
        if sum(nm == name for nm, _ in tracks) != 1 or not isinstance(mapping, dict):
            raise SystemExit('score_roles needs a unique track name and role map: ' + name)
    for name, notes in tracks:
        routing = {}
        default = score_role(name)
        for role, bars in rules.get(name, {}).items():
            if role not in PARTS:
                raise SystemExit('unknown score role: ' + role)
            if bars == '*':
                default = role
                continue
            try:
                selected = bars_of(bars)
            except ValueError:
                selected = []
            if not selected or min(selected) < 1 or routing.keys() & set(selected):
                raise SystemExit('invalid or overlapping score_roles bars for ' + name)
            routing.update(dict.fromkeys(selected, role))
        groups = collections.defaultdict(list)
        for note in notes:
            groups[routing.get(S.bar_of(note['c']), default)].append(note)
        for role, group in groups.items():
            yield name if role == default else name + ' ' + role, role, group


def cmd_spec(S, a):
    """the corrected notes as a notewright song spec (render it, then `check`): one track per role with the Orchard
    voices, or your own with --voices lead=<instrument>,keys=...,bass=...,drums=..."""
    voices = SPEC_VOICES.copy()
    for item in a.voices.split(',') if a.voices else ():
        role, _, instrument = item.strip().partition('=')
        if role.strip() not in voices or not instrument.strip():
            raise SystemExit('--voices expects role=instrument, roles: ' + ', '.join(voices))
        voices[role.strip()] = instrument.strip()
    pick = S.num if S.cfg.get('pickup_beats') else 0
    spec = {'title': a.title or S.cfg.get('title', 'song'), 'bpm': S.bpm, 'meter': S.num, 'instruments': {}, 'tracks': {}, 'notes': {}}
    swapped = collections.Counter()
    for nm, role, ns in score_parts(S, load_notes(os.path.join(S.folder, a.file))):
        _, layer, gain, velocity = PARTS[role]
        base = name = ''.join(ch for ch in nm if ch.isalnum() or ch in ' -_').strip() or role
        index = 1
        while name in spec['tracks']:
            index += 1
            name = '%s %d' % (base, index)
        spec['instruments'][role] = voices[role]
        spec['tracks'][name] = {'instrument': role, 'layer': layer, 'gain': gain}
        ev = []
        for n in ns:
            b = S.cell_beats(n['c']) + pick
            if b >= 0:
                kit = role == 'drums' and voices[role] == 'synth:score-kit'
                key = KIT.get(n['p'], 37) if kit else n['p']
                swapped[n['p'], key] += key != n['p']
                ev.append('%g %g %d @%g' % (round(b, 4), round(S.cell_beats(n['c'] + n['d']) + pick - b, 4) if role != 'drums' else 0.25, key,
                                            .55 if role == 'drums' and n['p'] in (42, 44, 46, 49, 51, 57) else velocity))
        spec['notes'][name] = ' | '.join(ev)
    path = os.path.join(S.folder, a.out)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(spec, f, ensure_ascii=False, indent=1)
    if sum(swapped.values()):
        print('drums the kit does not have, played by another piece: ' + ', '.join('%d by %d (%d)' % (*k, v) for k, v in sorted(swapped.items()) if v))
    print('%s: %d tracks; after rendering: check <wav> --t0 %.4f' % (path, len(spec['tracks']), pick * S.beat))


def cmd_compare(S, a):
    """JSON differences against original.wav on the measured song grid, including the pickup bar of a spec render."""
    from compare_wav import compare
    if S.side:
        raise SystemExit('compare measures stereo width directly. Use --side with check or cmp.')
    try:
        result = compare(os.path.join(S.folder, 'original.wav'), a.wav, S.bpm, S.num, S.t0, a.t0, a.limit)
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc))
    print(json.dumps(result, indent=2, allow_nan=False))


def _render(S, wav, t0):
    sr, y = read_wav(wav, S.side)
    if sr != S.sr:
        from scipy.signal import resample_poly
        divisor = math.gcd(sr, S.sr)
        y = resample_poly(y, S.sr // divisor, sr // divisor)
    return y


def cmd_check(S, a):
    """bar-by-bar spectral likeness of a render of the corrected notes and the original (1 = the same; timbre keeps it near
    0.8). Look for bars far below their neighbours, in the whole range, the bass and the top."""
    y = _render(S, a.wav, a.t0)
    ren = compute_spec(y, S.sr)
    n = a.bars or math.floor(min(len(S.x) / S.sr - S.t0, len(y) / S.sr - a.t0) / S.barlen + 1e-8)
    if n < 1:
        raise SystemExit('no complete aligned bars, check --t0')
    for name, lo, hi in (('whole C2-C7', 36, 96), ('bass E1-B2', 28, 47), ('top C5-C7', 72, 96)):
        vals = []
        for b in range(1, n + 1):
            u, v = S.barvec(b, lo=lo, hi=hi), S.barvec(b, lo=lo, hi=hi, spec=ren, t0=a.t0)
            vals.append(-1.0 if u is None or v is None else float(u @ v))
        print(name)
        for i in range(0, n, 8):
            print('  m%-3d ' % (i + 1) + ' '.join('%.2f' % v for v in vals[i:i + 8]))
        ok = [v for v in vals if v >= 0]
        if not ok:
            print('  no comparable bars')
            continue
        print('  median %.2f, lowest bars %s' % (float(np.median(ok)), ', '.join('m%d(%.2f)' % (i + 1, v) for i, v in sorted(enumerate(vals), key=lambda t: t[1])[:5])))


def cmd_cmp(S, a):
    """the same ruler on the original and on the render: per-cell level of pitches, averaged over bars of the same form.
    Loud only in the render = a note that is not there; loud only in the original = a missing note."""
    bars = bars_of(a.bars)
    ps = [pitch(x) for x in a.pitches.split(',')]
    y = _render(S, a.wav, a.t0).astype(np.float64)
    if not np.any(y) or not np.any(S.x):
        raise SystemExit('cannot match levels with a silent channel')
    g = math.sqrt(float(np.mean(S.x.astype(np.float64) ** 2)) / float(np.mean(y ** 2)))
    y = (y * g).astype(np.float32)
    for tag, x, dt in (('original', None, 0.0), ('render (%+.1f dB)' % (20 * math.log10(g)), y, a.t0 - S.t0)):
        print(tag)
        for p in ps:
            print('%-4s' % nn(p), _row([float(np.mean([S.tone(p, S.cell_t(S.at(b, c)) + 0.01 + dt, 0.11, x) for b in bars])) for c in range(S.cpb)]))


def cmd_notes(S, a):
    """the corrected notes (fixed_notes.json): a track by name prefix, or --drums. * = measured (78), ~ = inferred (64)"""
    with open(os.path.join(S.folder, a.file), encoding='utf-8') as f:
        T = json.load(f)['tracks']
    mark = lambda v: '' if v >= 100 else ('*' if v >= 78 else '~')      # noqa: E731
    for t in T:
        isdrum = t['name'].lower().startswith(('drum', 'perc'))
        if a.drums != isdrum or not (a.drums or t['name'].lower().startswith(a.track.lower())):
            continue
        for b in bars_of(a.bars):
            if a.drums:
                row = []
                for c in range(S.cpb):
                    x = ''.join(DRUM.get(p, str(p)) + mark(v) for cc, d, p, v in sorted(t['notes'], key=lambda n: n[2]) if cc == S.at(b, c))
                    row.append(x or '.')
                wd = max(len(x) for x in row) + 1
                print('m%-2d' % b, ''.join(x.ljust(wd) for x in row))
            else:
                row = sorted(n for n in t['notes'] if S.bar_of(n[0]) == b)
                print('m%-2d' % b, '  '.join('%d:%s/%d%s' % (c % S.cpb, nn(p), dd, mark(v)) for c, dd, p, v in row))


COLORS = ['#ff4d4d', '#4da6ff', '#33cc66', '#ffb31a', '#cc66ff', '#00cccc', '#ff66b3', '#999900', '#ff8000', '#8080ff', '#66ff66', '#ff0000']


def cmd_view(S, a):
    """picture (PNG) of the original's semitone spectrogram with the notes of a MIDI drawn on it. The transcription, or
    --over FIXED.mid --shift SEC for the corrected one (shift = t0, minus one bar when it has a pickup bar).
    Evidence for the reader, not a pitch reader: decide pitches with `peaks` and `level`."""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    Sp = S.spec['S']
    fr = S.fr
    m = midi_io.load(S.mid_path(a.over)) if a.over else S.midi[0]
    f = midi_io.tick_to_sec(m)
    sh = S.shift if a.shift is None else a.shift
    t0, t1 = S.bar_t(a.bar), S.bar_t(a.bar + a.n)
    x0, x1 = max(0, int(t0 * fr)), min(Sp.shape[1], int(t1 * fr))
    lo, hi = a.lo, a.hi
    img = 20 * np.log10(Sp[lo - PLO:hi - PLO + 1, x0:x1] + 1e-5)
    img = img - np.percentile(img, 99.5)
    fig, ax = plt.subplots(figsize=(19, 10), dpi=100)
    ax.imshow(img, origin='lower', aspect='auto', cmap='gray_r', vmin=-42, vmax=0, extent=[x0 / fr, x1 / fr, lo - 0.5, hi + 0.5], interpolation='nearest')
    for k in range(a.n * S.num + 1):
        x = t0 + k * S.beat
        ax.axvline(x, color='#0066ff' if k % S.num == 0 else '#99bbff', lw=1.2 if k % S.num == 0 else 0.5, alpha=0.8)
        if k % S.num == 0 and k < a.n * S.num:
            ax.text(x + 0.01, hi + 0.7, 'm%d' % (a.bar + k // S.num), color='#0044cc', fontsize=10)
    names = []
    for ti, tr in enumerate(m['tracks']):
        ns = [n for n in tr['notes'] if f(n['t']) + sh < t1 and f(n['t'] + n['d']) + sh > t0]
        if not ns:
            continue
        col = COLORS[ti % len(COLORS)]
        names.append((ti, tr['name'], col, len(ns)))
        if ns[0]['ch'] == 9:
            continue
        for n in ns:
            u, v = f(n['t']) + sh, f(n['t'] + n['d']) + sh
            ax.add_patch(plt.Rectangle((u, n['p'] - 0.45), max(0.02, v - u), 0.9, fill=False, ec=col, lw=1.4))
    ax.set_yticks(range(lo, hi + 1))
    ax.set_yticklabels([nn(p) if p % 12 in (0, 4, 7, 9) else '' for p in range(lo, hi + 1)], fontsize=7)
    for p in range(lo, hi + 1):
        if p % 12 == 0:
            ax.axhline(p - 0.5, color='#cc0000', lw=0.4, alpha=0.5)
    ax.set_xlim(t0, t1)
    ax.set_ylim(lo - 0.5, hi + 1.8)
    ax.set_title('%s  m%d-%d  (%.2f-%.2fs)' % (S.cfg.get('title', os.path.basename(S.folder)), a.bar, a.bar + a.n - 1, t0, t1), fontsize=9)
    for ti, nm, c, k in names:
        ax.plot([], [], color=c, label='[%d] %s (%d)' % (ti, nm, k))
    ax.legend(loc='upper right', fontsize=8, ncol=4)
    out = os.path.join(a.out or os.path.join(S.folder, 'view'), '%s_m%03d.png' % (a.tag, a.bar))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    fig.tight_layout()
    fig.savefig(out)
    print(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('folder')
    ap.add_argument('--mid', help='the transcription, when the folder holds more than one .mid')
    ap.add_argument('--side', action='store_true', help='measure the difference of the stereo channels: what is panned or wide, without the centre')
    sp = ap.add_subparsers(dest='cmd', required=True)

    def add(name, fn, *args):
        short = ' '.join((fn.__doc__ or '').split()).split('. ')[0].split(': ')[0].rstrip('.')
        p = sp.add_parser(name, help=short, description=fn.__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
        for flags, kw in args:
            p.add_argument(*flags, **kw)
        p.set_defaults(fn=fn)
    P = lambda *f, **k: (f, k)      # noqa: E731
    bars = P('bars', help='9-12 / 1,3,5 / 1-8,33-48')
    add('start', cmd_start, P('--title'), P('--as-written', action='store_true', help='keep the tempo and start the MIDI states instead of measuring them'))
    add('grid', cmd_grid, P('--bpm', type=float, help='search around this tempo instead of the transcription\'s'), P('--span', type=float, default=3.0), P('--write', action='store_true', help='store bpm, t0 and shift in song.json'))
    add('prep', cmd_prep)
    add('tracks', cmd_tracks)
    add('tempo', cmd_tempo, P('--bpm', type=float), P('--span', type=float, default=3.0))
    add('offset', cmd_offset, P('--max', type=float, default=5.0))
    add('form', cmd_form, P('--th', type=float, default=0.90))
    add('onsets', cmd_onsets, P('bar', type=int), P('n', type=int, nargs='?', default=1), P('--lo', type=float, default=150.0), P('--hi', type=float, default=12000.0),
        P('--summary', action='store_true'))
    add('dump', cmd_dump, bars, P('--lo', type=pitch, default=0), P('--hi', type=pitch, default=127), P('--tracks'))
    add('drums', cmd_drums, bars)
    add('hear', cmd_hear, bars, P('--lo', type=pitch, default=45), P('--hi', type=pitch, default=100), P('--th', type=float, default=8.0), P('--pr', type=float, default=8.0),
        P('--floor', type=float, default=-70.0, help='ignore pitches below this level'))
    add('peaks', cmd_peaks, bars, P('--lo', type=pitch, default=60), P('--hi', type=pitch, default=100), P('--top', type=int, default=4))
    add('level', cmd_level, bars, P('cells'), P('pitches'))
    add('fine', cmd_fine, P('bar', type=int), P('pitches'), P('c0', type=int, nargs='?', default=0), P('--n', type=int, default=8))
    add('sustain', cmd_sustain, bars, P('pitches'))
    add('ghost', cmd_ghost, P('--th', type=float, default=-50.0), P('--lo', type=pitch, default=53), P('--hi', type=pitch, default=127))
    add('low', cmd_low, bars, P('--pitches'), P('--lo', type=pitch, default=28), P('--hi', type=pitch, default=47), P('--max', type=pitch, default=52),
        P('--floor', type=float, default=-48.0), P('--kick-th', type=float, default=-36.0), P('--kick-rise', type=float, default=6.0))
    add('kick', cmd_kick, bars, P('--pitches', default='38,42,45'), P('--th', type=float, default=-36.0), P('--rise', type=float, default=6.0))
    add('hi', cmd_hi, bars, P('--band', help='lo-hi in Hz, default 7000-14000'))
    add('bands', cmd_bands, P('groups', nargs='+', help='bars of one form each, e.g. 13,17,33 14,18,34'), P('--band', action='append', help='extra band lo-hi in Hz'), P('--fall', action='store_true'))
    add('diff', cmd_diff, P('bar', type=int), P('others', help='bars with the same backing, e.g. 9-12 / 1,3,5'), P('--lo', type=pitch, default=52), P('--hi', type=pitch, default=96),
        P('--th', type=float, default=6.0), P('--floor', type=float, default=-55.0), P('--top', type=int, default=6))
    add('draft', cmd_draft, P('--mode', choices=['careful', 'normal', 'bold'], default='normal'), P('--tracks', choices=['roles', 'keep'], default='roles', help='sort the notes by role, or keep the tracks of the transcription'),
        P('--alike', type=float, help='likeness from which two bars count as the same music (default: from the song)'))
    add('trace', cmd_trace, P('--file', default='fixed_notes.json'), P('--midi', help='the corrected MIDI to compare with the notes'))
    add('spec', cmd_spec, P('--file', default='fixed_notes.json'), P('--out', default='spec.json'), P('--voices', help='role=instrument, roles: ' + ', '.join(PARTS)), P('--title'))
    downbeat = P('--t0', type=float, help='first full downbeat in the render, seconds (default: spec pickup or 0)')
    add('compare', cmd_compare, P('wav'), downbeat, P('--limit', type=int, default=8))
    add('check', cmd_check, P('wav'), downbeat, P('--bars', type=int))
    add('cmp', cmd_cmp, bars, P('pitches'), P('--wav', required=True), downbeat)
    add('notes', cmd_notes, P('track', nargs='?', default=''), bars, P('--drums', action='store_true'), P('--file', default='fixed_notes.json'))
    add('view', cmd_view, P('bar', type=int), P('n', type=int, nargs='?', default=4), P('--lo', type=pitch, default=28), P('--hi', type=pitch, default=100),
        P('--tag', default='raw'), P('--over', help='draw this MIDI instead of the transcription'), P('--shift', type=float),
        P('--out', help='folder for the PNG, default <song folder>/view'))
    a = ap.parse_args()
    if a.cmd == 'start':
        return cmd_start(a)
    song = Song(a.folder, a.mid, a.side)
    if a.cmd in ('compare', 'check', 'cmp') and a.t0 is None:
        a.t0 = song.barlen if song.cfg.get('pickup_beats') else 0.0
    a.fn(song, a)


if __name__ == '__main__':
    main()
