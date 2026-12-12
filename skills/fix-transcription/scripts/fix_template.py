#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fix.py - the corrections of ONE song, as a script that can be re-run. Copy this file into the song folder as fix.py and edit it.

    python fix.py                (PYTHONPATH must hold the skill's scripts folder, or set EAR_HOME to it)

Every rule below is a starting point that was right for some songs and wrong for others. Before you keep one, measure it on
this song with `ear.py` (the comment on each block names the command), and write what you decided into the change notes.
Each run rewrites <title> (fixed).mid, fixed_notes.json and fix_log.txt from the transcription - never edit those by hand.

To go on from the automatic draft instead of the raw transcription, run `ear.py <folder> draft` and take the notes from
`ear.load_notes(os.path.join(HERE, 'draft_notes.json'))` (a list of (track name, notes on the grid)) in place of block 1's Q and D;
blocks 3 and 4 have then been done. draft_log.txt says what it did and what it could not decide.

Velocity is the provenance of a note:  100 = as transcribed   78 = measured in the audio, or moved   64 = inferred from the pattern
"""
import os
import sys
import math
import collections

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.environ.get('EAR_HOME', HERE))
import ear  # noqa: E402

S = ear.Song(HERE)
CPB = S.cpb
LOG = []


def log(msg):
    LOG.append(msg)


def where(n):
    return 'm%d c%d %s' % (S.bar_of(n['c']), n['c'] % CPB, ear.nn(n['p']))


# ── 1. the transcription on the grid ────────────────────────────────────────────────────────────────────────────────
Q = [S.q(n) for n in S.notes]          # dict(c, d, p, v=100, tr)
D = [S.q(n) for n in S.drums]
LAST = max(n['c'] for n in Q + D) // CPB + 1
log('transcription: %d notes, %d drum hits, %d bars' % (len(Q), len(D), LAST))

# ── 2. the song (fill in from `ear.py form`, `tempo`, `hi`, `kick`) ────────────────────────────────────────────────────
BASS_TRACKS = set()        # track numbers whose low notes are the bass (`ear.py tracks`); empty = every track
BASS_MAX = ear.pitch('B2')  # notes at or below this are bass candidates
LEAD_MIN = ear.pitch('A4')  # the top note of a cell is melody when it is at least this high ...
CHORD_SIZE = 4             # ... unless it is the top of a chord of this many notes (then it is accompaniment)
GHOST_LOW, GHOST_UP = -46.0, -62.0   # a transcribed note quieter than this where it is written is not there (`ear.py ghost`)
SAME = []                  # groups of bars that sound alike AND are the same part, e.g. [[5, 7, 41], [13, 17, 33, 37]]
VOTE_GUARD = True          # a voted note must also sound in the bar it is added to (never bring back a ghost)
KICK_TH, KICK_RISE = -36.0, 6.0      # calibrate on bars whose kicks are transcribed (`ear.py kick`)
MEASURE_KICK = []          # bars where the kicks are measured instead of trusted, e.g. list(range(17, 45))


def loud(n):
    """level of a note where it is written; windows 1..3 inside the cell (window 0 holds the tail of the cell before,
    and a bass ducked by the kick only comes up after 90 ms)"""
    return max(S.fine(n['p'], n['c'])[1:])


# ── 3. notes that are not there ────────────────────────────────────────────────────────────────────────────────────
kept = []
for n in Q:
    lim = GHOST_LOW if n['p'] <= 47 else GHOST_UP
    lv = loud(n)
    if lv < lim:
        log('ghost  %s (%.0f dB) removed' % (where(n), lv))
    else:
        kept.append(n)
Q = kept

# ── 4. bass: one note at a time ────────────────────────────────────────────────────────────────────────────────────
bass, upper = [], []
for n in Q:
    (bass if n['p'] <= BASS_MAX and (not BASS_TRACKS or n['tr'] in BASS_TRACKS) else upper).append(n)
by = collections.defaultdict(list)
for n in bass:
    by[n['c']].append(n)
bass = []
for c, ns in sorted(by.items()):
    ns.sort(key=lambda n: n['p'])
    lo = ns[0]
    for n in ns[1:]:
        if n['p'] - lo['p'] in (12, 19, 24):
            # an octave / twelfth above the bass in the same cell is its overtone - unless the LOW one is the silent one
            if loud(lo) < loud(n) - 20:
                log('bass   %s is the real octave (the lower one is 20 dB down)' % where(n))
                lo = n
            else:
                log('bass   %s dropped: overtone of %s' % (where(n), ear.nn(lo['p'])))
        elif n['p'] > 47:
            upper.append(n)                 # a low chord note of the accompaniment
        else:
            log('bass   %s dropped: second low note in the cell (bass is one note at a time)' % where(n))
    bass.append(dict(lo))
# a transcribed bass note in a kick cell may be the kick itself: check `ear.py low <bars>` and `ear.py fine <bar> <pitch>`

# ── 5. lead / accompaniment ────────────────────────────────────────────────────────────────────────────────────────
by = collections.defaultdict(list)
for n in upper:
    by[n['c']].append(n)
lead, keys = [], []
for c, ns in sorted(by.items()):
    ns.sort(key=lambda n: -n['p'])
    top = ns[0]
    if top['p'] >= LEAD_MIN and len(ns) < CHORD_SIZE:
        lead.append(top)
        keys += ns[1:]
    else:
        keys += ns

# ── 6. bars of the same part vote ──────────────────────────────────────────────────────────────────────────────────
for group in SAME:
    for name, part in (('lead', lead), ('keys', keys), ('bass', bass)):
        have = {b: {(n['c'] % CPB, n['p']): n for n in part if S.bar_of(n['c']) == b} for b in group}
        count = collections.Counter(k for b in group for k in have[b])
        need = max(2, math.ceil(len(group) * 2 / 3))
        for (c, p), k in sorted(count.items()):
            if k < need:
                continue
            src = next(have[b][(c, p)] for b in group if (c, p) in have[b])
            for b in group:
                if (c, p) in have[b]:
                    continue
                cell = S.at(b, c)
                lv = S.level(p, cell)
                if VOTE_GUARD and lv < (GHOST_LOW if p <= 47 else GHOST_UP + 4):
                    continue
                v = 78 if S.heard(p, cell) else 64
                part.append(dict(c=cell, d=src['d'], p=p, v=v))
                log('vote   %s m%d c%d %s added (%d of %d bars have it, %.0f dB here, vel %d)' % (name, b, c, ear.nn(p), k, len(group), lv, v))

# ── 7. drums ───────────────────────────────────────────────────────────────────────────────────────────────────────
drums = [dict(c=n['c'], d=1, p=n['p'], v=100) for n in D]
have = {(n['c'], 36) for n in drums if n['p'] in (35, 36)}
for b in MEASURE_KICK:
    for c in range(CPB):
        cell = S.at(b, c)
        k = S.is_kick(cell, KICK_TH, KICK_RISE)
        if k and (cell, 36) not in have:
            drums.append(dict(c=cell, d=1, p=36, v=78))
            log('kick   m%d c%d added (%.0f dB)' % (b, c, S.kk(cell)))
        elif not k and (cell, 36) in have:
            drums = [n for n in drums if not (n['c'] == cell and n['p'] in (35, 36))]
            log('kick   m%d c%d removed (%.0f dB)' % (b, c, S.kk(cell)))
# hats / claps / crash: read `ear.py hi <bars>`; a section with no drums transcribed takes the pattern of a section of the
# same form (`ear.py bands`), kicks re-measured, vel 78 where the band supports the cell and 64 where it does not.

# ── 8. write ───────────────────────────────────────────────────────────────────────────────────────────────────────
lead, keys, bass, drums = (ear.dedupe(x) for x in (lead, keys, bass, drums))
title = S.cfg.get('title', os.path.basename(HERE))
ear.write_midi(S, [('Lead (melody)', 80, 0, lead), ('Keys (chords)', 4, 1, keys), ('Bass', 33, 2, bass), ('Drums', None, 9, drums)],
               os.path.join(HERE, '%s (fixed).mid' % title), title=title)
ear.save_notes(os.path.join(HERE, 'fixed_notes.json'), [('Lead (melody)', lead), ('Keys (chords)', keys), ('Bass', bass), ('Drums', drums)])
log('written: lead %d, keys %d, bass %d, drums %d' % (len(lead), len(keys), len(bass), len(drums)))
with open(os.path.join(HERE, 'fix_log.txt'), 'w', encoding='utf-8') as f:
    f.write('\n'.join(LOG) + '\n')
print('\n'.join(LOG[-12:]))
print('%d log lines -> fix_log.txt' % len(LOG))
