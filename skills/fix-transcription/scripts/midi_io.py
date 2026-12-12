# -*- coding: utf-8 -*-
"""Read and write Standard MIDI Files with the standard library only. Notes are dicts in ticks.

load(path) -> {'tpq': int, 'tempos': [(tick, usec_per_beat)], 'timesigs': [(tick, num, den)], 'keysigs': [(tick, sharps, minor)],
               'tracks': [{'name': str, 'program': {ch: prog}, 'notes': [dict(t, d, p, v, ch)], 'other': [(tick, bytes)]}]}
save(path, song)          the same structure back to a format-1 file
tick_to_sec(song)         -> function tick -> seconds (follows the tempo map)
python midi_io.py x.mid   prints tempo, meter and one line per track
"""
import struct

NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']


def nn(p):
    return '%s%d' % (NAMES[p % 12], p // 12 - 1)


def _vlq(data, i):
    v = 0
    while True:
        b = data[i]
        i += 1
        v = (v << 7) | (b & 0x7F)
        if not b & 0x80:
            return v, i


def load(path):
    with open(path, 'rb') as f:
        data = f.read()
    assert data[:4] == b'MThd'
    fmt, ntr, tpq = struct.unpack('>HHH', data[8:14])
    i = 14
    song = {'tpq': tpq, 'fmt': fmt, 'tempos': [], 'timesigs': [], 'keysigs': [], 'tracks': []}
    for _ in range(ntr):
        assert data[i:i + 4] == b'MTrk', data[i:i + 4]
        ln = struct.unpack('>I', data[i + 4:i + 8])[0]
        j = i + 8
        end = j + ln
        i = end
        tick = 0
        run = 0
        tr = {'name': '', 'program': {}, 'notes': [], 'other': []}
        on = {}
        while j < end:
            dt, j = _vlq(data, j)
            tick += dt
            st = data[j]
            if st == 0xFF:
                typ = data[j + 1]
                ln2, k = _vlq(data, j + 2)
                body = data[k:k + ln2]
                j = k + ln2
                if typ == 0x51:
                    song['tempos'].append((tick, int.from_bytes(body, 'big')))
                elif typ == 0x58:
                    song['timesigs'].append((tick, body[0], 2 ** body[1]))
                elif typ == 0x59:
                    song['keysigs'].append((tick, struct.unpack('b', body[:1])[0], body[1]))
                elif typ == 0x03:
                    tr['name'] = body.decode('utf-8', 'replace')
                elif typ == 0x2F:
                    pass
                else:
                    tr['other'].append((tick, bytes([0xFF, typ]) + bytes(_enc(ln2)) + body))
                continue
            if st in (0xF0, 0xF7):
                ln2, k = _vlq(data, j + 1)
                j = k + ln2
                continue
            if st & 0x80:
                run = st
                j += 1
            else:
                st = run
            hi = st & 0xF0
            ch = st & 0x0F
            if hi in (0x80, 0x90):
                p, v = data[j], data[j + 1]
                j += 2
                if hi == 0x90 and v > 0:
                    on.setdefault((ch, p), []).append((tick, v))
                else:
                    if on.get((ch, p)):
                        t0, v0 = on[(ch, p)].pop(0)
                        tr['notes'].append({'t': t0, 'd': max(1, tick - t0), 'p': p, 'v': v0, 'ch': ch})
            elif hi == 0xC0:
                tr['program'].setdefault(ch, data[j])
                tr['other'].append((tick, bytes([st, data[j]])))
                j += 1
            elif hi == 0xD0:
                j += 1
            else:
                tr['other'].append((tick, bytes([st, data[j], data[j + 1]])))
                j += 2
        tr['notes'].sort(key=lambda n: (n['t'], n['p']))
        song['tracks'].append(tr)
    if not song['tempos']:
        song['tempos'] = [(0, 500000)]
    song['tempos'].sort()
    return song


def _enc(v):
    if v < 0:
        raise ValueError('a MIDI delta time cannot be negative (%d): an event before time 0' % v)
    out = [v & 0x7F]
    v >>= 7
    while v:
        out.append((v & 0x7F) | 0x80)
        v >>= 7
    return bytes(reversed(out))


def save(path, song):
    chunks = []
    meta = []
    for t, us in song['tempos']:
        meta.append((t, 0, b'\xFF\x51\x03' + us.to_bytes(3, 'big')))
    for t, n, d in song['timesigs']:
        meta.append((t, 0, b'\xFF\x58\x04' + bytes([n, {1: 0, 2: 1, 4: 2, 8: 3, 16: 4}[d], 24, 8])))
    for t, sf, mi in song.get('keysigs', []):
        meta.append((t, 0, b'\xFF\x59\x02' + struct.pack('b', sf) + bytes([mi])))
    first = True
    for tr in song['tracks']:
        ev = []
        if first:
            ev += meta
        if tr.get('name'):
            nm = tr['name'].encode('utf-8')
            ev.append((0, 0, b'\xFF\x03' + _enc(len(nm)) + nm))
        for t, b in tr.get('other', []):
            ev.append((t, 1, b))
        for n in tr['notes']:
            ev.append((n['t'], 3, bytes([0x90 | n['ch'], n['p'], max(1, min(127, n['v']))])))
            ev.append((n['t'] + n['d'], 2, bytes([0x80 | n['ch'], n['p'], 0])))
        ev.sort(key=lambda e: (e[0], e[1]))
        body = bytearray()
        last = 0
        for t, _, b in ev:
            body += _enc(t - last) + b
            last = t
        body += b'\x00\xFF\x2F\x00'
        chunks.append(b'MTrk' + struct.pack('>I', len(body)) + bytes(body))
        first = False
    with open(path, 'wb') as f:
        f.write(b'MThd' + struct.pack('>IHHH', 6, 1, len(chunks), song['tpq']))
        for c in chunks:
            f.write(c)


def tick_to_sec(song):
    """Return a function tick -> seconds."""
    tp = song['tempos']
    tpq = song['tpq']
    marks = []
    sec = 0.0
    for i, (t, us) in enumerate(tp):
        if i:
            sec += (t - tp[i - 1][0]) * tp[i - 1][1] / 1e6 / tpq
        marks.append((t, sec, us))

    def f(tick):
        m = marks[0]
        for x in marks:
            if x[0] <= tick:
                m = x
            else:
                break
        return m[1] + (tick - m[0]) * m[2] / 1e6 / tpq
    return f


GM = ['Piano', 'BrightPiano', 'EGrand', 'HonkyTonk', 'EPiano1', 'EPiano2', 'Harpsi', 'Clav', 'Celesta', 'Glock', 'MusicBox', 'Vibes', 'Marimba', 'Xylo', 'TubBells', 'Dulcimer',
      'DrawOrgan', 'PercOrgan', 'RockOrgan', 'Church', 'Reed', 'Accordion', 'Harmonica', 'Tango', 'NylonGtr', 'SteelGtr', 'JazzGtr', 'CleanGtr', 'MutedGtr', 'OverdrGtr', 'DistGtr', 'GtrHarm',
      'AcBass', 'FingerBass', 'PickBass', 'Fretless', 'Slap1', 'Slap2', 'SynBass1', 'SynBass2', 'Violin', 'Viola', 'Cello', 'Contrabass', 'Tremolo', 'Pizz', 'Harp', 'Timpani',
      'Strings1', 'Strings2', 'SynStr1', 'SynStr2', 'ChoirAah', 'VoiceOoh', 'SynVoice', 'OrchHit', 'Trumpet', 'Trombone', 'Tuba', 'MuteTpt', 'FrHorn', 'Brass', 'SynBrass1', 'SynBrass2',
      'SopSax', 'AltoSax', 'TenorSax', 'BariSax', 'Oboe', 'EngHorn', 'Bassoon', 'Clarinet', 'Piccolo', 'Flute', 'Recorder', 'PanFlute', 'Bottle', 'Shaku', 'Whistle', 'Ocarina',
      'SquareLd', 'SawLd', 'Calliope', 'Chiff', 'Charang', 'VoiceLd', 'FifthsLd', 'BassLd', 'NewAge', 'WarmPad', 'Polysynth', 'ChoirPad', 'BowedPad', 'MetalPad', 'HaloPad', 'SweepPad'] + ['FX%d' % i for i in range(96, 128)]


if __name__ == '__main__':
    import sys
    s = load(sys.argv[1])
    f = tick_to_sec(s)
    print('tpq', s['tpq'], 'fmt', s['fmt'], 'tempos', [(t, round(6e7 / us, 2)) for t, us in s['tempos'][:6]], len(s['tempos']), 'timesig', s['timesigs'][:4], 'key', s['keysigs'][:3])
    for i, tr in enumerate(s['tracks']):
        ns = tr['notes']
        if not ns:
            print(i, repr(tr['name']), 'no notes')
            continue
        chs = sorted(set(n['ch'] for n in ns))
        ps = [n['p'] for n in ns]
        print(i, repr(tr['name']), 'ch', chs, 'prog', {c: GM[p] for c, p in tr['program'].items()}, 'notes', len(ns), 'range', nn(min(ps)), nn(max(ps)),
              'first %.2fs last %.2fs' % (f(ns[0]['t']), f(ns[-1]['t'] + ns[-1]['d'])))
