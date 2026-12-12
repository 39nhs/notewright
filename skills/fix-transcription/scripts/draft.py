#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""draft.py - a first correction of a transcription that calibrates itself on the song. Used by `ear.py draft`.

No threshold in here is a level in dB of some other song. The transcription is mostly right, so it is the teacher: every
(pitch, cell) of the song is measured (level, rise, how far it stands out, its overtones, what bars that sound alike have there),
a small model learns from the transcribed notes what "a note starts here" looks like IN THIS RECORDING, and every bar is judged
by a model that has not seen it (cross-validation by bars). What the model is as sure of as of the average transcribed note, but the
transcription lacks, is added; what it does not believe and what is also silent is removed. Everything else stays as it was.
Drum pieces are learned the same way from the bars that have them. (Confident learning: Northcutt et al. 2021.)

It is a draft: it needs a right grid (song.json), does not judge lengths or timbre, and says what it was unsure of.
"""
import collections
import math

import numpy as np

import ear

PIECES = [('kick', (35, 36)), ('snare', (38, 40)), ('rim', (37,)), ('clap', (39,)), ('hat', (42, 44)), ('open hat', (46,)), ('tom', (41, 43, 45, 47, 48, 50)),
          ('crash', (49, 52, 55, 57)), ('ride', (51, 53, 59))]
DRUM_BANDS = [(35, 70), (70, 130), (130, 260), (260, 600), (600, 1500), (1500, 3500), (3500, 7000), (7000, 11000), (11000, 16000)]
FOLDS = 5
NOTES_NEEDED, HITS_NEEDED = 60, 12      # fewer examples than this teach nothing: the part is left as transcribed
RUN, STROKE = 4, 2.5     # this many short notes in a row whose median stroke is less than this (dB) above chance are a held note
DOUBLED = 12             # a bass octave this much (dB) quieter than the note under it is an overtone, not a doubling
MASKED = 4               # dB that any cell of the pitch rises by: from here on a stroke cannot be seen
TRUST = 0.8         # notes are added from the belief at which this share of the places is transcribed (the rest are the candidates)
GONE = 0.01         # a transcribed note may only go when the model believes in it less than this, and a measurement says why
TAIL = 10, 0.1      # dB a pitch has fallen since the note before it started, and the belief up to which that counts: what is written there
                    # without a new stroke is that note ringing out (on known scores: 16 of 57 such notes found, none of 761 repeated notes taken)


# -- measuring the whole song at once
def grid_levels(S, cells, lo, hi):
    """{'on', 'pre', 'late'}[pitch - lo, cell] in dB: just after the cell, just before it, and 60 ms in (as Song.tone, vectorized)"""
    t = np.array([S.cell_t(c) for c in range(cells)])
    x = np.concatenate([np.zeros(S.sr, np.float32), S.x, np.zeros(S.sr, np.float32)])
    out = {k: np.full((hi - lo + 1, cells), -99.0, np.float32) for k in ('on', 'pre', 'late')}
    for p in range(lo, hi + 1):
        w = S.win(p)
        n = int(w * S.sr)
        f = 440 * 2 ** ((p - 69) / 12)
        kernel = (np.hanning(n) * np.exp(-2j * np.pi * f * np.arange(n) / S.sr)).astype(np.complex64)
        for name, at in (('on', t + 0.005), ('pre', t - 0.005 - w), ('late', t + 0.06)):
            a = (at * S.sr).astype(int) + S.sr
            ok = (a >= 0) & (a + n <= len(x))
            for part in np.array_split(np.flatnonzero(ok), max(1, cells // 400)):
                if len(part):
                    seg = x[a[part][:, None] + np.arange(n)]
                    out[name][p - lo, part] = 20 * np.log10(np.abs(seg @ kernel) / n + 1e-7)
    return out


def _shift(A, k, fill=0.0):
    """A moved k pitches up: row p of the result is row p - k of A"""
    B = np.full_like(A, fill)
    if k > 0:
        B[k:] = A[:-k]
    elif k < 0:
        B[:k] = A[-k:]
    return B


def siblings(S, bars, th=None, most=8):
    """{bar: [(likeness, bar)]} of the bars that sound alike. The limit comes from the song: bars of a dense loop are all 0.9
    alike, those of a ballad 0.7, so a sibling must stand out from how alike the song's bars are anyway."""
    vec = [S.barvec(b) for b in range(1, bars + 1)]
    have = [i for i, v in enumerate(vec) if v is not None]
    out = {b: [] for b in range(1, bars + 1)}
    if len(have) < 2:
        return out, 1.0
    M = np.array([vec[i] for i in have]) @ np.array([vec[i] for i in have]).T
    off = M[~np.eye(len(have), dtype=bool)]
    th = th or float(np.clip(np.percentile(off, 50) + 0.5 * (1 - np.percentile(off, 50)), 0.88, 0.96))
    for i, a in enumerate(have):
        row = sorted(((float(M[i, j]), have[j] + 1) for j in range(len(have)) if j != i and M[i, j] >= th), reverse=True)
        out[a + 1] = row[:most]
    return out, th


def support(Y, sib, bars, cpb, level=None):
    """share of a bar's siblings (weighted by likeness) that have the same event in the same cell, and how many siblings it has.
    With `level` also how loud the event is in the siblings that have it, against the same place here: a bar with fewer layers
    sounds like the full one, but a note it does not play is several dB down."""
    R = np.zeros(Y.shape, np.float32)
    n = np.zeros(Y.shape[1], np.float32)
    D = None if level is None else np.zeros(Y.shape, np.float32)
    for b in range(1, bars + 1):
        rows = [(w, o) for w, o in sib[b] if o * cpb <= Y.shape[1]]
        if not rows or b * cpb > Y.shape[1]:
            continue
        s = slice((b - 1) * cpb, b * cpb)
        R[:, s] = sum(w * Y[:, (o - 1) * cpb:o * cpb] for w, o in rows) / sum(w for w, _ in rows)
        n[s] = len(rows)
        if D is not None:
            has = sum(Y[:, (o - 1) * cpb:o * cpb] for _, o in rows)
            there = sum(Y[:, (o - 1) * cpb:o * cpb] * level[:, (o - 1) * cpb:o * cpb] for _, o in rows)
            D[:, s] = np.where(has > 0, level[:, s] - there / np.maximum(has, 1), 0)
    return (R, n) if D is None else (R, n, D)


# -- the model
def fit(X, y, l2=1.0, steps=25):
    """logistic regression by Newton steps"""
    w = np.zeros(X.shape[1])
    for _ in range(steps):
        p = 1 / (1 + np.exp(-np.clip(X @ w, -30, 30)))
        r = np.maximum(p * (1 - p), 1e-6)
        H = (X * r[:, None]).T @ X + l2 * np.eye(X.shape[1])
        step = np.linalg.solve(H, X.T @ (y - p) - l2 * w)
        w += step
        if np.abs(step).max() < 1e-4:
            break
    return w


def out_of_fold(X, y, use, bar):
    """probability of every row from a model that saw none of its bar's neighbourhood (bars go into folds four at a time)"""
    mean, sd = X[use].mean(0), X[use].std(0) + 1e-6
    Z = np.clip((X - mean) / sd, -6, 6)
    Z = np.concatenate([Z, Z[:, :6] ** 2, np.ones((len(Z), 1))], axis=1)
    fold = (bar // 4) % FOLDS
    P = np.zeros(len(y))
    for k in range(FOLDS):
        train = use & (fold != k)
        test = fold == k
        if test.any():
            P[test] = 1 / (1 + np.exp(-np.clip(Z[test] @ fit(Z[train], y[train]), -30, 30))) if y[train].sum() else 0
    return P


# -- notes
class Draft:
    def __init__(self, S, alike=None):
        self.S = S
        self.Q = [n for n in (S.q(n) for n in S.notes)]
        self.D = [S.q(n) for n in S.drums]
        self.log, self.doubt = [], []
        first = min([n['c'] for n in self.Q + self.D] or [0])
        if first < -S.cpb:                               # a written MIDI holds one bar in front of bar 1, no more
            gone = sum(n['c'] < -S.cpb for n in self.Q + self.D)
            self.log.append('%d events more than a bar before bar 1 dropped: they start before the recording does (is `shift` right?)' % gone)
            self.Q, self.D = [n for n in self.Q if n['c'] >= -S.cpb], [n for n in self.D if n['c'] >= -S.cpb]
        self.Q, self.early = [n for n in self.Q if n['c'] >= 0], [n for n in self.Q if n['c'] < 0]
        self.D, self.early_drums = [n for n in self.D if n['c'] >= 0], [n for n in self.D if n['c'] < 0]
        if self.early or self.early_drums:
            self.log.append('pickup: %d events before bar 1 left as they are' % (len(self.early) + len(self.early_drums)))
        self.bars = max(1, min(S.nbars, max([n['c'] for n in self.Q + self.D] or [0]) // S.cpb + 1))
        self.cells = self.bars * S.cpb
        past = [n for n in self.Q + self.D if n['c'] >= self.cells]
        if past:
            self.log.append('%d events after the end of the recording dropped' % len(past))
            self.Q, self.D = [n for n in self.Q if n['c'] < self.cells], [n for n in self.D if n['c'] < self.cells]
        self.written = {(n['c'], n['p']) for n in self.Q}
        self.Q = self._join(self.Q)
        self.sib, self.alike = siblings(S, self.bars, alike)
        self.bar = np.arange(self.cells) // S.cpb + 1
        self.stats = {}

    def where(self, p, c, drum=False):
        return 'm%d c%d %s' % (self.S.bar_of(c), c % self.S.cpb, p if drum else ear.nn(p))

    def _struck(self, p, c):
        """dB from the quietest moment just before the cell to the loudest just after it: 0 where a held note simply goes on"""
        S, t = self.S, self.S.cell_t(c)
        w, step = max(0.03, min(0.09, S.win(p) * 0.6)), min(S.beat / 16, 0.02)
        return max(S.tone(p, t + k * step, w) for k in range(4)) - min(S.tone(p, t - w + 0.005 - k * step, w) for k in range(3))

    def _join(self, Q):
        """Runs of one short pitch back to back are often one held note. One cell cannot tell (the rest of the mix masks it), the
        run as a whole can. What a stroke must beat is measured beside the run: in a dense mix any cell of that pitch "rises" by 7 dB
        because of the other notes, in a piano solo by 0. Where the mix is quiet enough to see a stroke, a run that rises no more
        than such cells becomes one note, cut only where a clear stroke is. Where it is not, the two look the same and the run stays
        (joining them anyway lost the repeated guitar notes of every fast song it was tried on)."""
        starts = {(n['c'], n['p']) for n in Q}
        by = collections.defaultdict(list)
        for n in sorted(Q, key=lambda n: n['c']):
            by[(n['tr'], n['p'])].append(n)
        runs, out = [], []
        for (_, p), ns in by.items():
            run = [ns[0]]
            for n in ns[1:] + [None]:
                if n is not None and 0 < n['c'] - run[-1]['c'] <= 2 and n['c'] <= run[-1]['c'] + run[-1]['d'] and run[-1]['d'] <= 2:
                    run.append(n)
                    continue
                if len(run) >= RUN:
                    a, b, reach = run[0]['c'], run[-1]['c'], 4 * self.S.cpb
                    idle = [c for c in range(max(1, a - reach), min(self.cells, b + reach)) if not any((c + k, p) in starts for k in (-1, 0, 1))]
                    idle = [self._struck(p, c) for c in idle[::max(1, len(idle) // 40)]]
                    chance = max(0.0, float(np.median(idle))) if len(idle) >= 12 else 0.0
                    runs.append((p, run, chance, [self._struck(p, m['c']) - chance for m in run[1:]]))
                else:
                    out += run
                run = [n]
        for p, run, noise, above in runs:
            if np.median(above) < STROKE and noise >= MASKED:
                self.doubt.append('%s: %d short notes in a row, or one held? Too dense to tell (any cell beside them rises by %.0f dB): left as written' % (
                    self.where(p, run[0]['c']), len(run), noise))
            elif np.median(above) < STROKE:
                cuts = [run[0]] + [m for m, v in zip(run[1:], above) if v >= 8 and self.S.heard(p, m['c'])]
                ends = [m['c'] for m in cuts[1:]] + [run[-1]['c'] + run[-1]['d']]
                if len(cuts) < len(run):
                    self.log.append('joined %s: %d short notes are %d held (they rise %.1f dB more than any cell beside them)' % (self.where(p, run[0]['c']), len(run), len(cuts), np.median(above)))
                run = [dict(m, d=e - m['c']) for m, e in zip(cuts, ends)]
            out += run
        self.log.sort(key=lambda x: int(x.split(' m', 1)[1].split()[0]) if x.startswith('joined') else 0)
        return sorted(out, key=lambda n: (n['c'], n['p']))

    def notes(self, strict=1.0):
        S, Q = self.S, self.Q
        if len(Q) < NOTES_NEEDED:
            self.log.append('notes: only %d transcribed, too few to learn from - left as they are' % len(Q))
            return [dict(n) for n in Q]
        lo, hi = max(21, min(n['p'] for n in Q) - 12), min(108, max(n['p'] for n in Q) + 12)      # notes outside A0..C8 are kept unjudged
        L = grid_levels(S, self.cells, lo, hi)
        on, pre, late = L['on'], L['pre'], L['late']
        near = np.stack([_shift(on, k, -80.0) for k in (-5, -4, -3, -2, 2, 3, 4, 5)])
        prom = on - np.median(near, axis=0)
        near = np.stack([_shift(late, k, -80.0) for k in (-5, -4, -3, -2, 2, 3, 4, 5)])
        prom_late = late - np.median(near, axis=0)
        loud = np.array([np.percentile(on[:, (b - 1) * S.cpb:b * S.cpb], 95) for b in range(1, self.bars + 1)])[self.bar - 1]
        level = on - loud
        Y = np.zeros(on.shape, np.float32)
        held = np.zeros(on.shape, bool)
        since = np.full(on.shape, -1, np.int32)           # the cell in which the note that sounds here starts
        for n in Q:
            if lo <= n['p'] <= hi:
                Y[n['p'] - lo, n['c']] = 1
                held[n['p'] - lo, n['c'] + 1:n['c'] + n['d']] = True
                since[n['p'] - lo, n['c']:n['c'] + n['d']] = n['c']
        around = Y.copy()
        around[:, 1:] = np.maximum(around[:, 1:], Y[:, :-1])
        around[:, :-1] = np.maximum(around[:, :-1], Y[:, 1:])
        sup, nsib, down = support(around, self.sib, self.bars, S.cpb, np.maximum(on, late))
        pc = np.array([1 + sum(1 for n in Q if n['p'] % 12 == k) for k in range(12)], float)
        pc = np.log(pc / pc.sum() * 12)
        pitch = np.arange(lo, hi + 1)
        reach = np.array([sum(1 for n in Q if abs(n['p'] - p) <= 2) for p in pitch], float)
        full = lambda v: np.broadcast_to(v, on.shape)      # noqa: E731
        sounding = np.maximum(Y, held)
        under = [_shift(sounding, k) for k in (12, 19, 24, 28)]
        # an overtone's level follows the note under it; a note of its own stands above what that overtone usually has in this song
        over = np.zeros(on.shape)
        for k in (12, 19, 24):
            below = _shift(on, k, -99)
            bare = (_shift(sounding, k) > 0) & (around == 0) & ~held
            usual = float(np.median((on - below)[bare])) if bare.sum() >= 20 else -12.0
            spread = np.where(_shift(sounding, k) > 0, on - below - usual, 12)
            over = spread if k == 12 else np.minimum(over, spread)
        over = np.clip(over, -12, 12)
        feats = [level, on - pre, prom, prom_late, late - on, sup,
                 (on - pre) - np.median(on - pre, axis=0), level * 0 + full(nsib > 0), np.maximum(sup - 0.5, 0),
                 under[0], under[1], np.maximum(under[2], under[3]), np.maximum(_shift(on, 12, -99) - on, -30), np.maximum(_shift(on, 19, -99) - on, -30),
                 _shift(Y, -12), full(pc[pitch % 12][:, None]), full(np.log1p(reach)[:, None]), full(((pitch - 60) / 24.0)[:, None]),
                 full(((pitch - 60) / 24.0)[:, None] ** 2), full(np.log1p(Y.sum(0))), held * 1.0,
                 np.maximum(_shift(on, 1, -99), _shift(on, -1, -99)) - on, over, np.clip(down, -20, 6), np.clip(down, -20, 0) * sup]
        X = np.stack([np.asarray(f, np.float64).ravel() for f in feats], axis=1)
        y = Y.ravel().astype(float)
        use = ((around == 0) | (Y == 1)).ravel()          # the cell beside a note is neither an example nor a counter-example
        P = out_of_fold(X, y, use, np.tile(self.bar, len(pitch))).reshape(on.shape)
        top = np.ones(P.shape, bool)
        top[:, 1:] &= P[:, 1:] >= P[:, :-1]
        top[:, :-1] &= P[:, :-1] > P[:, 1:]
        # A layer left out of EVERY bar of a part: the transcription of the like bars cannot bring it back, and the sound alone is no
        # proof (drums with a pitch repeat as faithfully as notes do; tried on known scores: 100% right in one, 3% in another).
        # So these are only pointed at: pitches that start here and in most of the bars that sound alike, with no note to explain them.
        rise = on - pre
        need = [max(8.0, float(np.percentile(v[Y == 1], 40))) for v in (rise, prom)]
        beside = np.maximum(_shift(on, 1, -99), _shift(on, -1, -99))
        starts = ((rise >= need[0]) & (prom >= need[1]) & (over >= 3) & (on >= beside) & (level >= np.percentile(level[Y == 1], 15))).astype(np.float32)
        again, _ = support(starts, self.sib, self.bars, S.cpb)
        sounds = np.maximum(sounding, (rise >= 6) & (prom >= 6))
        root = np.maximum.reduce([_shift(sounds, k) for k in (12, 19, 24)])
        layer = (starts > 0) & (again >= 0.6) & (nsib >= 2) & (around == 0) & ~held & (root == 0) & (pitch[:, None] >= 50) & (rise - np.median(rise, axis=0) >= 10)
        for b in range(1, self.bars + 1):
            found = [(c, int(pitch[i])) for c in range((b - 1) * S.cpb, min(self.cells, b * S.cpb)) for i in np.flatnonzero(layer[:, c])]
            if len(found) >= 3:
                self.doubt.append('m%d a layer may be missing here and in the bars like it, or it is a drum with a pitch: %s' % (
                    b, ' '.join('%d:%s' % (c % S.cpb, ear.nn(p)) for c, p in found)))
        # How far its own belief can be trusted in this recording: of the places it is that sure of, how many are transcribed?
        share = lambda t: float((around[top & (P >= t)] > 0).mean()) if (top & (P >= t)).any() else 0.0      # noqa: E731
        sure = next((t for t in np.arange(0.6, 0.96, 0.05) if share(t) >= TRUST), None)
        if sure is None:
            sure = 0.95
            self.doubt.append('notes: even where the model is surest only %d%% is transcribed (grid wrong, or a sparse transcription?): check the grid first' % round(100 * share(sure)))
        sure = float(min(0.97, sure * strict)) if strict >= 1 else float(sure * strict)
        self.stats['notes'] = dict(belief=round(sure, 2), transcribed_there=round(share(sure), 2), kept=len(Q))
        quiet = float(np.percentile(level[around == 0], 50))      # as quiet as a pitch nobody wrote
        self.m = dict(P=P, lo=lo, around=around, top=top, over=over, prom=np.maximum(prom, prom_late), rise=on - pre, sup=sup, down=down)
        out = []
        for n in Q:
            if not lo <= n['p'] <= hi:
                out.append(dict(n))
                continue
            i, c = n['p'] - lo, n['c']
            span = slice(max(0, c - 1), min(self.cells, c + 2))
            belief, stands = P[i, span].max(), max(prom[i, span].max(), prom_late[i, span].max())
            over_beside = max(on[k, span].max() for k in (i - 1, i + 1) if 0 <= k < len(on)) - on[i, span].max()
            why = None
            if belief < GONE / strict:
                if stands < 3 or (stands < 6 and max(level[i, span].max(), (late - loud)[i, span].max()) < quiet):
                    why = 'not in the recording'      # as quiet as a pitch nobody wrote - unless it stands out the way a heard note does
                elif over[i, span].max() < 0:
                    why = 'no louder than the overtone of the note under it'
                elif over_beside >= 6:
                    why = 'the semitone beside it is %.0f dB louder' % over_beside
            if why is None and c > 0 and 0 <= since[i, c - 1] < c and rise[i, span].max() < 3:
                # written where the same pitch was already sounding, and nothing strikes: a ringing note written twice.
                # The cell before belongs to the note before when that one starts there; otherwise a belief there may be this note's.
                a = since[i, c - 1]
                fell = on[i, a:a + 2].max() - max(on[i, c], late[i, c])
                if fell >= TAIL[0] and P[i, (c if a >= c - 2 else c - 1):c + 2].max() < TAIL[1] / strict:
                    why = 'the %s before it ringing out: no new stroke, %.0f dB under where that one starts' % (ear.nn(n['p']), fell)
            if why is None and belief < 0.2 and over[i, c:c + 2].max() < 3:
                why = 'an overtone: %.0f dB against what the note under it gives anyway' % over[i, c]
            under_it = i - 12
            if why is None and n['p'] < 60 and under_it >= 0 and Y[under_it, c]:
                # a bass written in octaves throughout teaches nothing about its overtone; an octave that is played is about as loud
                gap = np.maximum(on, late)[under_it, c] - np.maximum(on, late)[i, c]
                if gap >= DOUBLED:
                    why = 'the octave of the bass, %.0f dB under it: its overtone' % gap
            if why:
                self.log.append('gone   %s (belief %.3f, %.0f dB, stands out %.0f dB): %s' % (self.where(n['p'], c), belief, on[i, c], stands, why))
                continue
            out.append(dict(n))
            if belief < 0.05:
                self.doubt.append('%s transcribed and kept, belief only %.2f' % (self.where(n['p'], c), belief))
        for i, c in sorted(zip(*np.nonzero(top & (P >= 0.6 * sure) & (around == 0))), key=lambda t: (t[1], t[0])):
            p, at = int(pitch[i]), self.where(int(pitch[i]), int(c))
            heard = on[i, c] - pre[i, c] >= 6 and prom[i, c] >= 6
            if max(prom[i, c], prom_late[i, c]) < 3 or over[i, c] < 3:
                continue                                  # the recording does not hold it, or only as the overtone of the note under it
            if not heard and sup[i, c] < 0.5:
                continue                                  # neither rises nor repeats
            if sup[i, c] > 0 and down[i, c] < -6 and not (heard and sup[i, c] < 0.5):
                continue                                  # the bars that have it have it clearly louder: this bar lacks that layer
            if P[i, c] < sure:
                self.doubt.append('%s not transcribed, maybe there (belief %.2f)' % (at, P[i, c]))
                continue
            if (int(c), p) in self.written:
                continue                                  # it was written here and joined into a held note
            like = self._like(p, c)
            out.append(dict(c=int(c), d=like['d'] if like else self._length(p, c, late[i] - loud, prom_late[i]), p=p, v=78 if heard else 64,
                            tr=like['tr'] if like else self._track(p, c)))
            self.log.append('missed %s added (belief %.2f, rises %.0f dB, stands out %.0f dB, %d%% of %d bars like this have it) vel %d' % (
                at, P[i, c], on[i, c] - pre[i, c], max(prom[i, c], prom_late[i, c]), round(100 * sup[i, c]), nsib[c], 78 if heard else 64))
        return sorted(out, key=lambda n: (n['c'], n['p']))

    def _like(self, p, c):
        """the same note in the closest bar that has it: its length and track"""
        for _, o in self.sib[int(self.bar[c])]:
            at = (o - 1) * self.S.cpb + c % self.S.cpb
            for n in self.Q:
                if n['p'] == p and abs(n['c'] - at) <= 1:
                    return n
        return None

    def _track(self, p, c):
        near = sorted((abs(n['p'] - p) + abs(n['c'] - c) / 16.0, n['tr']) for n in self.Q)[:7]
        return collections.Counter(t for _, t in near).most_common(1)[0][0]

    def _length(self, p, c, level, prom):
        d = 1
        while c + d < self.cells and d < self.S.cpb and level[c + d] >= level[c] - 14 and prom[c + d] >= 3:
            d += 1
        return d

    # -- drums
    def drums(self, strict=1.0):
        S, D = self.S, self.D
        out = [dict(c=n['c'], d=1, p=n['p'], v=100) for n in D]
        if not D:
            return out
        if len(D) < HITS_NEEDED:
            self.log.append('drums: only %d transcribed, too few to learn from - left as they are' % len(D))
            return out
        R, lev = [], []
        for band in DRUM_BANDS:
            if band[1] < S.sr / 2 - 200:
                R.append([S.rise(band, c) for c in range(self.cells)])
                lev.append([20 * math.log10(S._seg(band, S.cell_t(c) + 0.005, S.cell_t(c) + 0.045)) for c in range(self.cells)])
        R, lev = np.array(R), np.array(lev)
        lev = lev - np.array([np.percentile(lev, 90, axis=1)]).T
        # how many hits a bar has against the bars like it: a bar the transcriber skipped must not teach "no drums here"
        count = np.bincount([S.bar_of(n['c']) for n in D], minlength=self.bars + 1)[1:self.bars + 1].astype(float)
        usual = np.array([max([count[b - 1]] + [count[o - 1] for _, o in self.sib[b]]) for b in range(1, self.bars + 1)])
        full = (count >= 0.5 * usual) & (count > 0)
        for name, keys in PIECES:
            mine = [n for n in D if n['p'] in keys]
            if len(mine) < HITS_NEEDED:
                continue
            Y = np.zeros((1, self.cells), np.float32)
            Y[0, [n['c'] for n in mine]] = 1
            teach = np.where(full[self.bar - 1], 1, 0)
            sup, nsib = support(Y * teach, self.sib, self.bars, S.cpb)
            cell = np.arange(self.cells) % S.cpb
            habit = np.array([Y[0][(cell == k) & (teach == 1)].mean() if ((cell == k) & (teach == 1)).any() else 0 for k in range(S.cpb)])[cell]
            X = np.concatenate([R, lev, sup, np.maximum(sup - 0.5, 0), habit[None], (nsib > 0)[None] * 1.0], axis=0).T.astype(float)
            P = out_of_fold(X, Y[0].astype(float), teach == 1, self.bar)
            seen = teach == 1
            hit, said = Y[0] == 1, P >= 0.5
            precision = (hit & said & seen).sum() / max(1, (said & seen).sum())
            recall = (hit & said & seen).sum() / max(1, (hit & seen).sum())
            self.stats[name] = dict(precision=round(float(precision), 3), recall=round(float(recall), 3), hits=len(mine))
            if precision < 0.8 or recall < 0.5:
                self.doubt.append('%s: cannot be told apart in this recording (precision %.2f, recall %.2f on the bars that have it) - left as transcribed' % (name, precision, recall))
                continue
            sure = max(0.5, float(P[hit & seen].mean())) if strict == 1 else 0.5 + 0.45 * strict / 2
            key = collections.Counter(n['p'] for n in mine).most_common(1)[0][0]
            got = {n['c'] for n in mine}
            for c in np.flatnonzero((P >= sure) & ~hit):
                c = int(c)
                if c - 1 in got or c + 1 in got:
                    continue
                measured = R[:, c].max() >= 6
                if not measured:
                    continue
                v = 78 if sup[0, c] < 0.5 or R[:, c].max() >= 10 else 64
                out.append(dict(c=c, d=1, p=key, v=v))
                self.log.append('missed %s %s added (belief %.2f, %d%% of %d bars like this have it) vel %d' % (self.where(key, c, True), name, P[c], round(100 * sup[0, c]), nsib[c], v))
        return out


def roles(S, notes):
    """lead / chords / bass by what the notes do: the lowest note of a cell below the widest gap under the middle register is the
    bass, the top note of a cell above the song's middle is the lead unless it caps a big chord"""
    ps = np.array([n['p'] for n in notes])
    if not len(ps):
        return [], [], []
    low = np.bincount(ps, minlength=128)
    cut = min(range(43, 53), key=lambda k: (low[k:k + 2].sum(), abs(k - 47)))      # the emptiest place between G2 and E3
    top = max(64, int(np.percentile(ps[ps >= cut], 60))) if (ps >= cut).any() else 69
    by = collections.defaultdict(list)
    for n in notes:
        by[n['c']].append(n)
    lead, keys, bass = [], [], []
    for c, ns in sorted(by.items()):
        ns.sort(key=lambda n: n['p'])
        if ns[0]['p'] < cut:
            bass.append(ns.pop(0))
        if ns and ns[-1]['p'] >= top and len(ns) < 5:
            lead.append(ns.pop())
        keys += ns
    return lead, keys, bass
