"""Listening: a WAV (a render, a recording, a sound effect) turned into material Claude can reason about, because it cannot hear.

The renderer (`renderer listen`, engine/Renderer/Listen.cs) measures; this module interprets:
- a beat grid (the spec's own tempo map for a render, the detected beats for a recording) and the bars on it;
- per bar: level, energy (0-10 within the song), brightness, sharpness, width, onsets per beat, drum hits, chord, transcribed notes;
- sections (the spec's, or found from where the bars change and labelled by which ones sound alike), with what changes into each;
- with a spec: how much of each track can be picked out of the mix (its notes found by pitch, its drum hits found as onsets);
- a score estimate: transcribed notes quantized to the grid, split into melody / harmony / bass / drums, written as an editable spec
  (and MIDI + MusicXML through the normal exporters);
- findings: where something is weak, flat, buried, repeated or harsh, with the evidence and the spec levers that change it.
Everything is relative to the file: energy and the section comparisons say how parts of one song differ, not how good it is.
"""
import bisect
import json
import math
import re
from pathlib import Path

from . import engine, paths, theory
from .notes import name as note_name

FIELDS = ("rmsDb", "peakDb", "low", "lowMid", "mid", "highMid", "high", "centroidHz", "flatness", "loudness", "sharpness", "width", "onset", "tonal")
BANDS = ("low", "lowMid", "mid", "highMid", "high")
DRUM_NAMES = ("kick", "snare", "hat")
LIFT_NAMES = re.compile(r"chorus|hook|drop|refrain|climax|후렴|사비|サビ", re.I)
EARLY = .03                   # onsets are found up to this much before the hit: a hit on the bar line belongs to that bar
SOUND_SECONDS = 8.0           # shorter than this, without a steady beat: a sound effect or one-shot, not a song


class ListenError(ValueError):
    pass


# ---------- helpers ----------

def _power_mean(values):
    values = [v for v in values if v is not None and v > -150]
    return round(10 * math.log10(sum(10 ** (v / 10) for v in values) / len(values)), 1) if values else None


def _mean(values, digits=2):
    values = [v for v in values if v is not None]
    return round(sum(values) / len(values), digits) if values else None


def _median(values):
    values = sorted(v for v in values if v is not None)
    return values[len(values) // 2] if values else None


def _clock(seconds):
    seconds = max(0.0, seconds)
    return f"{int(seconds // 60)}:{seconds % 60:04.1f}"


def _cos(a, b):
    num = sum(x * y for x, y in zip(a, b))
    da, db = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return num / (da * db) if da > 0 and db > 0 else (1.0 if da == db else 0.0)


class Grid:
    """Seconds ↔ beats from the seconds of whole beats (times[i] is beat first + i); linear between beats, extended past the ends."""

    def __init__(self, times, first=0.0):
        if len(times) < 2:
            raise ListenError("a beat grid needs at least two beats")
        self.times, self.first = list(times), first

    def seconds(self, beat):
        t, i = self.times, beat - self.first
        if i <= 0:
            return t[0] + i * (t[1] - t[0])
        if i >= len(t) - 1:
            return t[-1] + (i - len(t) + 1) * (t[-1] - t[-2])
        k = int(i)
        return t[k] + (i - k) * (t[k + 1] - t[k])

    def beat(self, seconds):
        t = self.times
        if seconds <= t[0]:
            return self.first + (seconds - t[0]) / (t[1] - t[0])
        if seconds >= t[-1]:
            return self.first + len(t) - 1 + (seconds - t[-1]) / (t[-1] - t[-2])
        k = bisect.bisect_right(t, seconds) - 1
        return self.first + k + (seconds - t[k]) / (t[k + 1] - t[k])


# ---------- analysis ----------

def analyze(wav, *, meta=None, seconds_at=None, start_beat=0.0, end_beat=None, stems_dir=None, beats_per_bar=None, min_bpm=60, max_bpm=200,
            bpm=None, grid_division=4, transcribe_render=False, compare=None, zoom=None, voices=6):
    """Everything listen knows about a WAV (see the module docstring). meta + seconds_at: the compiled spec that made the render and
    its beat → seconds function (the render plays start_beat up to end_beat, then only its tail rings out); a render is transcribed
    only with transcribe_render (its spec is the score). Returns (summary for stdout, full report for listen.json)."""
    wav = paths.extended(wav)
    if not wav.exists():
        raise FileNotFoundError(f"{wav} not found")
    per_bar = beats_per_bar or (meta["meter"] if meta else 4)
    raw = engine.listen(wav, per_bar, min_bpm, max_bpm, voices=voices)
    fps, frames, chroma = raw["fps"], raw["frames"], raw["chroma"]
    index = {name: i for i, name in enumerate(raw["frameFields"])}
    detected = raw.get("beats")
    seconds = raw["seconds"]
    adjusted = None
    if bpm and meta is None:
        detected = _beats_at(bpm, raw["onsets"], seconds, per_bar, detected)
    elif meta is None and detected:
        detected, adjusted = _correct_tempo(detected, raw["onsets"], seconds, max_bpm)

    # what kind of audio: a song (bars and sections) or a sound (envelope and timbre)
    steady = detected and detected["confidence"] >= .3
    if meta is None and seconds < SOUND_SECONDS and not steady:
        summary = _sound(raw, index, wav)
        return summary, dict(summary, frames=frames, onsets=raw["onsets"], notes=raw["notes"])
    if meta is None and not detected:
        # long but no pulse to follow (ambient, rubato): bars of 2 s so sections and chords can still be placed in time
        detected = {"bpm": 120.0, "confidence": 0.0, "drift": 0.0, "downbeatIndex": 0,
                    "beatSeconds": [i * .5 for i in range(int(seconds / .5) + 2)]}

    # ---- grid and bars
    notes_detected = [dict(zip(raw["noteFields"], n)) for n in raw["notes"]]
    if meta is not None:
        offset = seconds_at(start_beat)
        last = start_beat + seconds_at_inverse_beats(seconds_at, start_beat, seconds) + 2
        beats = list(range(int(math.floor(start_beat)), int(math.ceil(last)) + 2))
        grid = Grid([seconds_at(b) - offset for b in beats], beats[0])
        starts = meta.get("barStarts") or [b * per_bar for b in range(int(meta["loop"] // per_bar) + 1)]
        stop = min(meta["loop"], end_beat) if end_beat is not None else meta["loop"]
        bar_starts = [b for b in starts if b < stop - 1e-6] + [stop]
        tempo = {"source": "spec", "bpm": meta["bpm"], "beatsPerBar": per_bar}
        if detected:
            tempo["detectedBpm"] = detected["bpm"]
    else:
        times = list(detected["beatSeconds"])
        down = max(0, detected["downbeatIndex"])
        while len(times) >= 2 and times[0] - (times[1] - times[0]) >= -.05:     # beats the detector left out before its first one
            times.insert(0, times[0] - (times[1] - times[0]))
            down += 1
        meter = None
        if detected["confidence"] > 0 and len(times) >= 12:
            # beats per bar (3 or 4, unless given) and where bar 1 falls: the beat phase with the most kicks, note starts and chord changes
            per_bar, down, meter = _meter(times, raw["onsets"], raw["notes"], chroma, fps, (per_bar,) if beats_per_bar else (3, 4),
                                          raw["envelope"].get("startSeconds", 0))
        # bar 1 is the first bar line once the music has started: the detector may pick a later one with the same phase
        sound = raw["envelope"].get("startSeconds", 0)
        while down - per_bar >= 0 and times[down - per_bar] >= sound - .15:
            down -= per_bar
        grid = Grid(times, -down)
        last_beat = grid.beat(seconds)
        first_bar = math.floor(grid.beat(0) / per_bar)
        bar_starts = [b * per_bar for b in range(first_bar, int(math.ceil(last_beat / per_bar)) + 1)]
        while len(bar_starts) > 2 and grid.seconds(bar_starts[-2]) > seconds - .5 * (grid.seconds(bar_starts[-1]) - grid.seconds(bar_starts[-2])):
            bar_starts.pop()                          # the last bar is mostly past the end of the file
        if len(bar_starts) > 2 and grid.seconds(bar_starts[1]) < .25 * (grid.seconds(bar_starts[2]) - grid.seconds(bar_starts[1])):
            bar_starts.pop(0)                         # a sliver before bar 1 (the music starts a hair before the beat): no pickup
        tempo = {"source": "given" if detected.get("given") else "detected", "bpm": detected["bpm"], "confidence": detected["confidence"],
                 "drift": detected["drift"], "beatsPerBar": per_bar, "downbeatSeconds": round(times[down], 3)}
        if meter:
            tempo["meter"] = meter
        if adjusted:
            tempo["adjusted"], tempo["detectedBpm"] = adjusted, detected["detectedBpm"]
        if detected.get("given"):
            tempo["detectedBpm"] = detected["detectedBpm"]
            tempo["confidence"] = 1.0            # the user's tempo; "onBeat" says how many onsets fall on it
            tempo["onBeat"] = detected["confidence"]
        if detected["confidence"] == 0 and not detected.get("given"):
            tempo["note"] = "no beat found (free time or no rhythm part): bars are 2-second slots, not the music's bars; give --bpm if it has one"
        elif detected["confidence"] < .5 and not detected.get("given"):
            tempo["note"] = "the beat is a guess (low confidence): bar numbers and the score's rhythm may be off; give --bpm or check by ear"
    numbers = list(range(1, len(bar_starts))) if meta is not None else [int(round(b / per_bar)) + 1 for b in bar_starts[:-1]]
    bars = _bars(bar_starts, numbers, grid, frames, chroma, index, fps, raw["onsets"], notes_detected, seconds, grid_division)
    loudest = max((b["levelDb"] for b in bars if b["levelDb"] is not None), default=None)
    while len(bars) > 2 and (bars[-1]["levelDb"] is None or loudest is not None and bars[-1]["levelDb"] < loudest - 45):
        bars.pop()                                    # silence after the music (a render tail): nothing to judge there
    _energy(bars)
    _similarity(bars)

    # ---- sections
    if meta is not None:
        sections = []
        heard_from, heard_to = bars[0]["beat"], bars[-1]["beat"] + bars[-1]["beats"]
        for s in meta["sections"]:                    # clipped to the bars heard (a --bars or --section render plays part of one)
            first, last = max(s["beat"], heard_from), min(s["beat"] + s["beats"], heard_to)
            if last - first < 1e-6:
                continue
            a, b = _bar_index(bars, first), _bar_index(bars, last - 1e-6)
            if a is None or b is None:
                continue
            sections.append({"name": s["name"], "from": a, "to": b})
    else:
        sections = _find_sections(bars)
    sections = [_section(bars, s) for s in sections]
    for prev, s in zip(sections, sections[1:]):
        s["into"] = _lift(prev, s)

    # ---- what the mix lets through (with a spec): each track's notes / hits found in the audio
    audibility = None
    if meta is not None:
        audibility = _audibility(meta, sections, bars, grid, notes_detected, raw["onsets"])
    stems = None
    if stems_dir:
        stems = _stems(Path(stems_dir), sections, bars, grid, frames, index, fps, per_bar, min_bpm, max_bpm, voices)

    # ---- key, chords, the score estimate
    key, key_confidence = _key(notes_detected, bars)
    if meta is not None and meta.get("key"):
        key_text = meta.get("keyName") or str(meta["key"])
    else:
        key_text = str(key) if key else None
    for s in sections:
        s["chords"] = _progression([b["chord"] or "-" for b in bars[s["from"]:s["to"] + 1]])
    tuning = _tuning(notes_detected)

    transcription = None
    if meta is None or transcribe_render:
        transcription = transcribe(notes_detected, raw["onsets"], grid, bars, per_bar, grid_division, key_text, tempo["bpm"],
                                   wav.stem, stems)

    layers = {t["name"]: t["layer"] for t in meta["tracks"]} if meta is not None else {}
    findings = _findings(bars, sections, audibility, stems, tempo, tuning, meta is not None, layers)

    overview = {
        "seconds": seconds, "levelDb": _power_mean([f[index["rmsDb"]] for f in frames]),
        "peakDb": raw["envelope"].get("peakDb"), "loudness": _mean([f[index["loudness"]] for f in frames], 1),
        "sharpness": _weighted(frames, index, "sharpness"), "brightHz": _weighted(frames, index, "centroidHz", 0),
        "width": _mean([f[index["width"]] for f in frames]), "bands": {b: _power_mean([f[index[b]] for f in frames]) for b in BANDS},
        "noteCount": len(notes_detected), "onsetsPerBeat": round(len(raw["onsets"]) / max(1, grid.beat(seconds) - grid.beat(0)), 2),
    }
    report = {"ok": True, "file": str(wav), "kind": "music", "tempo": tempo, "key": key_text,
              "keyConfidence": round(key_confidence, 2) if meta is None else None, "tuning": tuning, "overview": overview,
              "sections": sections, "findings": findings}
    if audibility is not None:
        report["audibility"] = audibility
    if stems:
        report["stems"] = {name: {k: v for k, v in s.items() if k != "notes" and k != "onsets"} for name, s in stems.items()}
    report["barFields"] = list(BAR_FIELDS)
    report["bars"] = [_bar_row(b) for b in bars]
    if zoom:
        report["zoom"] = _zoom(bars, zoom, grid, notes_detected, raw["onsets"], per_bar, grid_division)
    full = dict(report, barsFull=bars, notes=raw["notes"], noteFields=raw["noteFields"], onsets=raw["onsets"],
                onsetFields=raw["onsetFields"], envelope=raw["envelope"])
    if transcription:
        report["transcription"] = {k: v for k, v in transcription.items() if k != "spec"}
        full["transcription"] = transcription
    if compare:
        report["changes"] = changes(compare, full)
    if report.get("keyConfidence") is None:
        report.pop("keyConfidence")
    return report, full


def _grid_fit(onsets, period, phase_step=.005):
    """(share of onset strength within 30 ms of a grid of this period, best phase)."""
    total = sum(o[2] for o in onsets) or 1.0
    best = (0.0, 0.0)
    for step in range(max(1, int(period / phase_step))):
        p = step * phase_step
        share = sum(o[2] for o in onsets if abs((o[0] - p + period / 2) % period - period / 2) < .03) / total
        if share > best[0]:
            best = (share, p)
    return best


def _accent(onsets, period, phase):
    """Mean onset strength on the beats over that between them (the off-beat eighths): below 1 the grid sits on the off-beats."""
    on = [o[2] for o in onsets if abs((o[0] - phase + period / 2) % period - period / 2) < .03]
    off = [o[2] for o in onsets if abs((o[0] - phase) % period - period / 2) < .03]
    mean_off = sum(off) / len(off) if off else 0
    return (sum(on) / len(on) if on else 0) / mean_off if mean_off > 0 else 2.0


def _thirds(onsets, period, phase):
    """Kick and snare strength at the beat, at a third and two thirds of it, and halfway: (third / beat, half / third, hits)."""
    bins = [0.0] * 12
    hits = 0
    for o in onsets:
        if "kick" in o[1] or "snare" in o[1]:
            bins[int(round((o[0] - phase) % period / period * 12)) % 12] += o[2]
            hits += 1
    third = min(bins[4], bins[8])
    return third / bins[0] if bins[0] > 0 else 0.0, bins[6] / third if third > 0 else 9.0, hits


def _correct_tempo(detected, onsets, seconds, max_bpm=200):
    """The detector's octave, 3:2 and swing slips, fixed: a fast grid whose beats are mostly empty is half time (slow ballads,
    orchestral, ambient); kicks and snares as strong a third and two thirds into each beat as on it, and not halfway, mean the
    detector took three fast beats for two (a 180 BPM rock song read as 120: the beat is 3/2 as fast); an unsure grid whose off-beats
    are louder than its beats has locked onto swung eighths (try 2/3, 1/2, 3/4 of it). Checked on rendered songs at 64, 80 and swung
    96 BPM, on a 180 BPM band recording and its remake, and on straight songs, which it leaves alone. Returns (beats, reason)."""
    bpm, conf = detected["bpm"], detected["confidence"]
    period = 60.0 / bpm
    times = detected["beatSeconds"]
    per_beat = len(onsets) / (seconds / period) if seconds > 0 else 9.0
    if per_beat < .6 and bpm / 2 >= 45 and len(times) >= 8:
        # every other detected beat (it keeps following a drifting or slowing tempo); the half with more onsets on it
        def on_beats(ts):
            return sum(o[2] for o in onsets for t in ts if abs(o[0] - t) < .04)
        half = max((times[0::2], times[1::2]), key=on_beats)
        beats = dict(detected, bpm=round(bpm / 2, 2), beatSeconds=half, downbeatIndex=0, detectedBpm=bpm)
        return beats, f"half time: only {per_beat:.2f} onsets per detected beat"
    if bpm * 1.5 <= max_bpm:
        _, phase = _grid_fit(onsets, period)
        third, half, hits = _thirds(onsets, period, phase)
        if hits >= 32 and third >= .6 and half <= .5:
            new_bpm, phase = _refine(onsets, bpm * 1.5)
            p = 60.0 / new_bpm
            grid = [phase + k * p for k in range(int((seconds - phase) / p) + 2)]
            beats = dict(detected, bpm=round(new_bpm, 2), beatSeconds=grid, downbeatIndex=0, drift=0.0, detectedBpm=bpm)
            return beats, (f"3:2: kicks and snares fall a third and two thirds into each detected beat ({third:.2f} of the beat's), "
                           "so the beat is 3/2 as fast")
    if conf < .8:
        _, phase = _grid_fit(onsets, period)
        if _accent(onsets, period, phase) < .85:
            options = []
            for factor in (2 / 3, 1 / 2, 3 / 4):
                p = period / factor
                fit, ph = _grid_fit(onsets, p)
                options.append((_accent(onsets, p, ph) * fit, bpm * factor))
            new_bpm, phase = _refine(onsets, max(options)[1])
            p = 60.0 / new_bpm
            grid = [phase + k * p for k in range(int((seconds - phase) / p) + 2)]
            beats = dict(detected, bpm=round(new_bpm, 2), beatSeconds=grid, downbeatIndex=0, drift=0.0, detectedBpm=bpm)
            return beats, "swing: the detected beats sat on the off-beats; the beat is the stronger, slower pulse"
    return detected, None


def _refine(onsets, bpm):
    """Tempo within 2 % and phase that put the most onset strength on the beats (a constant grid drifts if the tempo is a hair off)."""
    best = (-1.0, bpm, 0.0)
    candidate = bpm * .98
    while candidate <= bpm * 1.02:
        p = 60.0 / candidate
        for step in range(max(1, int(p / .01))):
            ph = step * .01
            s = sum(o[2] for o in onsets if abs((o[0] - ph + p / 2) % p - p / 2) < .03)
            if s > best[0]:
                best = (s, candidate, ph)
        candidate += .1
    return best[1], best[2]


def _meter(times, onsets, notes, chroma, fps, choices=(3, 4), start=0.0):
    """(beats per bar, index of a bar line in times, how it was chosen). Per beat: onset strength, kick strength, note starts and how
    much the pitch content changes there; a meter whose bar line recurs with clearly more of them wins (3 needs 1.3x the evidence of
    4). The bar line is the phase with the most of them, chord changes counting double; when another phase is nearly as strong (a
    kick on every beat), the beat where the music starts wins, since most music starts on a bar line. 7 of 7 rendered songs right."""
    n = len(times)
    acc, kick, starts, change = [0.0] * n, [0.0] * n, [0.0] * n, [0.0] * n
    for o in onsets:
        k = bisect.bisect_left(times, o[0])
        for j in (k - 1, k):
            if 0 <= j < n and abs(o[0] - times[j]) < .04:
                acc[j] += o[2]
                if "kick" in o[1]:
                    kick[j] += o[2]
    for note in notes:                  # a note's start is less exact than an onset: a fifth of a beat either side
        k = bisect.bisect_left(times, note[0])
        j = min((x for x in (k - 1, k) if 0 <= x < n), key=lambda x: abs(note[0] - times[x]), default=None)
        if j is not None and abs(note[0] - times[j]) < .2 * (times[min(n - 1, j + 1)] - times[max(0, j - 1)]) / 2:
            starts[j] += note[4] * min(2.0, note[1] - note[0])

    def profile(a, b):
        fa = max(0, int(a * fps))
        fb = max(fa + 1, int(b * fps))
        return [sum(row[i] for row in chroma[fa:fb]) for i in range(12)]
    for k in range(1, n - 1):
        change[k] = 1 - _cos(profile(times[k - 1], times[k]), profile(times[k], times[k + 1]))

    def contrast(series, m):
        best = 0.0
        for p in range(m):
            on = series[p::m]
            off = [series[k] for k in range(n) if (k - p) % m]
            a, b = sum(on) / max(1, len(on)), sum(off) / max(1, len(off))
            best = max(best, (a - b) / ((a + b) / 2) if a + b > 0 else 0.0)
        return best
    series = (acc, kick, starts, change)
    scores = {m: sum(contrast(x, m) for x in series) for m in choices}
    if len(choices) == 1:
        m = choices[0]
    else:
        m = 3 if scores.get(3, 0) > 1.3 * scores.get(4, 0) else 4
    tops = [max(x) or 1.0 for x in series]
    combined = [acc[k] / tops[0] + kick[k] / tops[1] + starts[k] / tops[2] + 2 * change[k] / tops[3] for k in range(n)]
    strength = [sum(combined[p::m]) / max(1, len(combined[p::m])) for p in range(m)]
    phase = max(range(m), key=lambda p: strength[p])
    first = min(range(n), key=lambda k: abs(times[k] - start)) % m
    if strength[first] >= .75 * strength[phase]:
        phase = first
    how = "given" if len(choices) == 1 else f"detected (evidence for 3: {scores.get(3, 0):.2f}, for 4: {scores.get(4, 0):.2f})"
    return m, phase, how


def _beats_at(bpm, onsets, seconds, per_bar, detected):
    """A beat grid at a given tempo (the user knows it; swing and odd feels fool the detector): the phase that lines up the most onset
    strength, and the bar line on the beat with the most kicks."""
    period = 60.0 / bpm
    best, phase = -1.0, 0.0
    for step in range(int(period / .005)):
        p = step * .005
        score = sum(o[2] for o in onsets if abs((o[0] - p + period / 2) % period - period / 2) < .03)
        if score > best:
            best, phase = score, p
    times = [phase + k * period for k in range(int((seconds - phase) / period) + 2)]
    kicks = [0.0] * per_bar
    for o in onsets:
        k = int(round((o[0] - phase) / period))
        if abs(o[0] - phase - k * period) < .04 and "kick" in o[1]:
            kicks[k % per_bar] += o[2]
    down = max(range(per_bar), key=lambda b: kicks[b])
    hit = sum(1 for o in onsets if abs((o[0] - phase + period / 2) % period - period / 2) < .03)
    return {"bpm": round(bpm, 2), "confidence": round(hit / max(1, len(onsets)), 2), "drift": 0.0, "downbeatIndex": down,
            "beatSeconds": [round(t, 4) for t in times], "given": True, "detectedBpm": detected["bpm"] if detected else None}


def seconds_at_inverse_beats(seconds_at, start, seconds):
    """How many beats after `start` the audio lasts (seconds_at is increasing)."""
    lo, hi, base = 0.0, 1.0, seconds_at(start)
    while seconds_at(start + hi) - base < seconds and hi < 1e5:
        hi *= 2
    for _ in range(50):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if seconds_at(start + mid) - base < seconds else (lo, mid)
    return hi


def _weighted(frames, index, field, digits=2):
    """A frame value weighted by the frame's power (quiet frames say little about brightness or sharpness)."""
    num = den = 0.0
    for f in frames:
        w = 10 ** (f[index["rmsDb"]] / 10) if f[index["rmsDb"]] > -150 else 0
        num, den = num + w * f[index[field]], den + w
    return round(num / den, digits) if den > 0 else None


# ---------- bars ----------

BAR_FIELDS = ("bar", "time", "levelDb", "energy", "brightHz", "sharpness", "width", "onsetsPerBeat", "drums", "chord", "notes", "sameAs")


def _bars(bar_starts, numbers, grid, frames, chroma, index, fps, onsets, notes, seconds, division):
    """Per bar (bar_starts in beats on the grid, numbers 1-based; 0 is a pickup before the first downbeat)."""
    bars = []
    for i in range(len(bar_starts) - 1):
        a_beat, b_beat = bar_starts[i], bar_starts[i + 1]
        a, b = grid.seconds(a_beat), grid.seconds(b_beat)
        if b <= 0 or a >= seconds:
            continue
        fa, fb = max(0, int(a * fps)), min(len(frames), max(int(a * fps) + 1, int(math.ceil(b * fps))))
        rows = frames[fa:fb]
        if not rows:
            continue
        beats = b_beat - a_beat
        power = [10 ** (r[index["rmsDb"]] / 10) if r[index["rmsDb"]] > -150 else 0 for r in rows]
        wsum = sum(power)
        def wmean(field, digits=2):
            return round(sum(p * r[index[field]] for p, r in zip(power, rows)) / wsum, digits) if wsum > 0 else None
        pc = [sum(c[k] for c in chroma[fa:fb]) for k in range(12)] if chroma else [0] * 12
        hits = [o for o in onsets if a - EARLY <= o[0] < b - EARLY]
        drums = {d: sum(1 for o in hits if d in o[1].split("+")) for d in DRUM_NAMES}
        steps = int(round(beats * division))
        rhythm = [0.0] * max(1, steps)
        for o in hits:
            step = int(round((grid.beat(o[0]) - a_beat) * division))
            if 0 <= step < len(rhythm):
                rhythm[step] = max(rhythm[step], o[2])
        inside = [n for n in notes if a <= n["start"] < b]
        sounding = [n for n in notes if n["start"] < b and n["end"] > a]
        weights = {}
        for n in sounding:
            overlap = min(b, n["end"]) - max(a, n["start"])
            weights[n["key"] % 12] = weights.get(n["key"] % 12, 0) + overlap * n["velocity"]
        for k in range(12):
            if pc[k] > 0:
                weights[k] = weights.get(k, 0) + .5 * pc[k] / max(1, len(rows)) * (b - a)
        low = min((n["key"] for n in sounding), default=None)
        chord = theory.name_chord(weights, low) if weights else None
        bars.append({
            "bar": numbers[i], "beat": a_beat, "beats": beats, "start": round(max(0.0, a), 3), "end": round(min(seconds, b), 3),
            "levelDb": _power_mean([r[index["rmsDb"]] for r in rows]), "peakDb": max(r[index["peakDb"]] for r in rows),
            "loudness": _mean([r[index["loudness"]] for r in rows], 1), "sharpness": wmean("sharpness"), "brightHz": wmean("centroidHz", 0),
            "noisiness": wmean("flatness", 3), "width": _mean([r[index["width"]] for r in rows]), "tonal": _mean([r[index["tonal"]] for r in rows], 3),
            "bands": {band: _power_mean([r[index[band]] for r in rows]) for band in BANDS},
            "onsetsPerBeat": round(len(hits) / beats, 2) if beats else 0, "drums": drums, "rhythm": [round(x, 2) for x in rhythm],
            "chroma": [round(x / (max(pc) or 1), 2) for x in pc], "chord": str(chord) if chord else None,
            "notes": len(inside), "lowest": min((n["key"] for n in inside), default=None), "highest": max((n["key"] for n in inside), default=None),
        })
    if not bars:
        raise ListenError("no bars inside the audio (is the beat grid right?)")
    return bars


def _bar_index(bars, beat):
    for i, b in enumerate(bars):
        if b["beat"] - 1e-6 <= beat < b["beat"] + b["beats"] - 1e-9:
            return i
    return None


def _energy(bars):
    """Energy 0-10 within the song: loudness counts most, then how busy, how much top end (cymbals, air) and how wide (min-max over
    the sounding bars). Not brightness: a bass entering lowers the spectral centroid while the song gets bigger."""
    sounding = [b for b in bars if b["levelDb"] is not None]
    if not sounding:
        return
    floor = max(b["levelDb"] for b in sounding) - 40
    def norm(values):
        lo, hi = min(values), max(values)
        return [(v - lo) / (hi - lo) if hi > lo else .5 for v in values]
    level = norm([max(floor, b["levelDb"]) + 10 * math.log2(max(.01, b["loudness"] or .01)) / 2 for b in sounding])
    busy = norm([b["onsetsPerBeat"] + .3 * b["notes"] / max(1, b["beats"]) for b in sounding])
    top = norm([max(floor, _power_mean([b["bands"]["highMid"], b["bands"]["high"]]) or floor) for b in sounding])
    wide = norm([b["width"] or 0 for b in sounding])
    for b, l, d, t, w in zip(sounding, level, busy, top, wide):
        b["energy"] = round(10 * (.5 * l + .25 * d + .15 * t + .1 * w), 1)
    for b in bars:
        b.setdefault("energy", 0.0)


def _features(b):
    level = b["levelDb"] or -60
    return [level / 6, math.log2(max(50, b["brightHz"] or 50)) * 1.5, b["onsetsPerBeat"], (b["noisiness"] or 0) * 4,
            (b["width"] or 0) * 4, ((b["bands"]["low"] or -80) - level) / 6, ((b["bands"]["highMid"] or -80) - level) / 6,
            ((b["highest"] or 48) - 60) / 5, b["notes"] / max(1, b["beats"]) / 2]


def _bar_similarity(a, b):
    """0..1: how alike two bars sound (harmony 45 %, rhythm 25 %, level and timbre 30 %)."""
    fa, fb = _features(a), _features(b)
    distance = math.sqrt(sum((x - y) ** 2 for x, y in zip(fa, fb)))
    ra, rb = a["rhythm"], b["rhythm"]
    rhythm = _cos(ra, rb) if len(ra) == len(rb) else .5
    return .45 * _cos(a["chroma"], b["chroma"]) + .25 * rhythm + .3 * math.exp(-distance)


def _similarity(bars):
    """For each bar the earlier bar it sounds most like (4 or 8 bars back, or any earlier one) when they are nearly the same."""
    for i, b in enumerate(bars):
        best, where = 0.0, None
        for j in range(i):
            s = _bar_similarity(b, bars[j])
            if s > best:
                best, where = s, j
        b["similarity"] = round(best, 3)
        b["sameAs"] = bars[where]["bar"] if where is not None and best >= .93 else None


def _bar_row(b):
    drums = " ".join(f"{d[0]}{b['drums'][d]}" for d in DRUM_NAMES if b["drums"][d])
    notes = f"{note_name(b['lowest'])}-{note_name(b['highest'])} ×{b['notes']}" if b["notes"] else ""
    return [b["bar"], _clock(b["start"]), b["levelDb"], b["energy"], b["brightHz"], b["sharpness"], b["width"], b["onsetsPerBeat"],
            drums, b["chord"], notes, b["sameAs"]]


# ---------- sections ----------

def _texture(b):
    level = b["levelDb"] or -80
    return [level, b["loudness"] or 0, *[(b["bands"][k] or -90) - level for k in BANDS], b["onsetsPerBeat"], b["notes"] / max(1, b["beats"]),
            b["highest"] or 48, b["lowest"] or 60, b["width"] or 0, b["noisiness"] or 0,
            *[b["drums"][d] / max(1, b["beats"]) for d in DRUM_NAMES]]


def _find_sections(bars):
    """Boundaries where the texture changes (level, band balance, density, register, width, drums; each z-scored over the song) between
    the bars before and after, on phrase lines when close; sections whose bars sound alike (harmony, rhythm, texture) share a letter
    (A, B, ...) and get a guess at their role."""
    n = len(bars)
    if n < 6:
        return [{"name": "A1", "from": 0, "to": n - 1, "label": "A"}]
    sim = [[_bar_similarity(bars[i], bars[j]) for j in range(n)] for i in range(n)]
    x = [_texture(b) for b in bars]
    dims = len(x[0])
    mean = [sum(v[k] for v in x) / n for k in range(dims)]
    std = [math.sqrt(sum((v[k] - mean[k]) ** 2 for v in x) / n) or 1.0 for k in range(dims)]
    z = [[(v[k] - mean[k]) / std[k] for k in range(dims)] for v in x]
    w = 4 if n >= 16 else 2
    novelty = [0.0] * n
    for i in range(1, n):
        a, b = z[max(0, i - w):i], z[i:min(n, i + w)]
        ma = [sum(v[k] for v in a) / len(a) for k in range(dims)]
        mb = [sum(v[k] for v in b) / len(b) for k in range(dims)]
        novelty[i] = math.sqrt(sum((p - q) ** 2 for p, q in zip(ma, mb)) / dims)
    candidates = sorted((i for i in range(1, n - 1) if novelty[i] >= .35 and novelty[i] >= max(novelty[max(1, i - 3):i + 4])),
                        key=lambda i: -novelty[i])
    phrase = max(2, w)
    cuts = []
    for i in candidates:
        for snap in (i, i - 1, i + 1):    # a phrase line (every 4 bars from the first) one bar away wins if it is nearly as strong
            if 0 < snap < n and snap % phrase == 0 and novelty[snap] >= .7 * novelty[i]:
                i = snap
                break
        if all(abs(i - c) >= phrase for c in cuts):
            cuts.append(i)
    cuts = sorted(cuts)
    spans = [(a, b - 1) for a, b in zip([0] + cuts, cuts + [n])]
    # letters: a section joins the first earlier letter whose bars sound alike
    profiles, letters, sections = [], [], []
    for a, b in spans:
        best, letter = 0.0, None
        for (pa, pb), lt in zip(profiles, letters):
            s = sum(sim[x][y] for x in range(a, b + 1) for y in range(pa, pb + 1)) / ((b - a + 1) * (pb - pa + 1))
            if s > best:
                best, letter = s, lt
        if letter is None or best < .82:
            letter = chr(ord("A") + len(set(letters))) if len(set(letters)) < 26 else "Z"
        profiles.append((a, b))
        letters.append(letter)
    count = {}
    for (a, b), letter in zip(spans, letters):
        count[letter] = count.get(letter, 0) + 1
        sections.append({"name": f"{letter}{count[letter]}", "from": a, "to": b, "label": letter})
    _guess_roles(sections, bars, letters)
    return sections


def _guess_roles(sections, bars, letters):
    energy = {s["name"]: sum(b["energy"] for b in bars[s["from"]:s["to"] + 1]) / (s["to"] - s["from"] + 1) for s in sections}
    by_letter = {}
    for s in sections:
        by_letter.setdefault(s["label"], []).append(energy[s["name"]])
    repeated = {lt: sum(v) / len(v) for lt, v in by_letter.items() if len(v) >= 2}
    chorus = max(repeated, key=repeated.get) if repeated else None
    mean_energy = sum(energy.values()) / len(energy)
    for i, s in enumerate(sections):
        e = energy[s["name"]]
        if s["label"] == chorus:
            s["guess"] = "chorus"
        elif i == 0 and e < mean_energy - 1.5 and len(sections) > 2:
            s["guess"] = "intro"
        elif i == len(sections) - 1 and e < mean_energy - 1.5 and len(sections) > 2:
            s["guess"] = "outro"
        elif s["label"] in repeated:
            s["guess"] = "verse"
        elif e >= max(energy.values()) - 1e-9:
            s["guess"] = "peak"
        elif repeated and i > 0:
            s["guess"] = "bridge"


def _section(bars, s):
    part = bars[s["from"]:s["to"] + 1]
    out = {"name": s["name"]}
    if s.get("guess"):
        out["guess"] = s["guess"]
    out.update({
        "bars": [part[0]["bar"], part[-1]["bar"]], "time": [_clock(part[0]["start"]), _clock(part[-1]["end"])],
        "seconds": [part[0]["start"], part[-1]["end"]],
        "energy": round(sum(b["energy"] for b in part) / len(part), 1), "levelDb": _power_mean([b["levelDb"] for b in part]),
        "loudness": _mean([b["loudness"] for b in part], 1), "brightHz": _mean([b["brightHz"] for b in part], 0),
        "sharpness": _mean([b["sharpness"] for b in part]), "width": _mean([b["width"] for b in part]),
        "onsetsPerBeat": _mean([b["onsetsPerBeat"] for b in part]),
        "drumsPerBar": {d: round(sum(b["drums"][d] for b in part) / len(part), 1) for d in DRUM_NAMES},
        "bands": {band: _power_mean([b["bands"][band] for b in part]) for band in BANDS},
        "notesPerBar": round(sum(b["notes"] for b in part) / len(part), 1),
        "range": None, "from": s["from"], "to": s["to"],
    })
    lows = [b["lowest"] for b in part if b["lowest"] is not None]
    highs = [b["highest"] for b in part if b["highest"] is not None]
    if lows:
        out["range"] = f"{note_name(min(lows))}-{note_name(max(highs))}"
        out["top"] = max(highs)
    repeats = sum(1 for b in part if b["sameAs"] is not None and b["sameAs"] >= part[0]["bar"])
    if repeats:
        out["repeatedBars"] = repeats
    return out


def _lift(a, b):
    """What changes going from section a into section b (b minus a)."""
    out = {"energy": round(b["energy"] - a["energy"], 1)}
    for key, digits in (("levelDb", 1), ("brightHz", 0), ("width", 2), ("onsetsPerBeat", 2), ("sharpness", 2)):
        if a.get(key) is not None and b.get(key) is not None:
            out[key] = round(b[key] - a[key], digits)
    if a.get("top") is not None and b.get("top") is not None:
        out["topNote"] = b["top"] - a["top"]
    return out


# The modes of a major scale by the degree their tonic sits on (locrian left out: no song is in it)
DEGREE_MODES = {0: "major", 2: "dorian", 4: "phrygian", 5: "lydian", 7: "mixolydian", 9: "minor"}
MINOR_THIRD = {"minor", "dorian", "phrygian"}


def _key(notes, bars):
    """(Key, margin over the runner-up). Two steps, because the notes alone cannot tell A minor from C major or G mixolydian:
    the seven notes (the major scale that holds the most of the music), then which of them is home: the note the bass dwells on
    (most), the melody's long notes (phrases end at home), the first and last chord of the music's loud part (fades and pickups
    left out), and a tonic chord whose third agrees with the mode (an F7-heavy blues is not in F minor). Major and minor win close
    calls. Right on 7 of 7 rendered songs (A minor, E minor, Bb blues, D lydian, F major ii-V, G mixolydian, D major), but a song
    built on ii-V that rarely lands on its tonic chord (bossa) wins by a small margin: report the margin."""
    weights, bass, held = [0.0] * 12, [0.0] * 12, [0.0] * 12
    for n in notes:
        d = (n["end"] - n["start"]) * n["velocity"]
        weights[n["key"] % 12] += d
        if n["key"] < 52:
            bass[n["key"] % 12] += d
        elif n["key"] >= 55 and n["end"] - n["start"] >= 1.0:
            held[n["key"] % 12] += d
    if sum(weights) <= 0:
        return None, 0.0
    bass_total, held_total = sum(bass) or 1.0, sum(held) or 1.0
    parent = max(range(12), key=lambda r: sum(weights[(r + i) % 12] for i in theory.SCALES["major"]))
    chords = []
    for b in bars:
        if b["chord"]:
            name = b["chord"]
            split = 2 if len(name) > 1 and name[1] in "#b" else 1
            chords.append((theory.Key.parse(name[:split]).tonic, name[split:], b["levelDb"]))
    levels = sorted(c[2] for c in chords if c[2] is not None)
    floor = levels[len(levels) // 2] - 20 if levels else -999
    loud = [root for root, _, level in chords if level is not None and level >= floor]

    def third(quality):
        if quality.startswith("maj"):
            return 1
        if quality.startswith("m") or quality.startswith("dim"):
            return -1
        return 0 if quality.startswith("sus") or quality == "5" else 1
    scores = []
    for degree, mode in DEGREE_MODES.items():
        tonic = (parent + degree) % 12
        thirds = [third(q) for root, q, _ in chords if root == tonic]
        agree = (sum(thirds) / len(thirds)) * (-1 if mode in MINOR_THIRD else 1) * min(1.0, len(thirds) / 3) if thirds else 0.0
        score = (1.5 * bass[tonic] / bass_total + .5 * held[tonic] / held_total
                 + (.2 if loud and loud[0] == tonic else 0) + (.2 if loud and loud[-1] == tonic else 0)
                 + .1 * agree + (.05 if mode in ("major", "minor") else 0))
        scores.append((score, tonic, mode))
    scores.sort(reverse=True)
    return theory.Key(scores[0][1], scores[0][2]), scores[0][0] - scores[1][0]


def _progression(chords):
    parts, i = [], 0
    while i < len(chords):
        j = i
        while j + 1 < len(chords) and chords[j + 1] == chords[i]:
            j += 1
        parts.append(chords[i] + (f":{j - i + 1}" if j > i else ""))
        i = j + 1
    return " ".join(parts)


# ---------- audibility, stems, tuning ----------

def _audibility(meta, sections, bars, grid, detected, onsets):
    """Per track and section: the share of the track's notes whose pitch is found in the mix while they sound (drums: hits found as
    onsets of their kind). Low means the part is masked or too quiet to pick out (or too dense for the 6 pitches a frame can hold)."""
    by_key = {}
    for n in detected:
        by_key.setdefault(n["key"], []).append((n["start"], n["end"]))
    kinds = {35: "kick", 36: "kick", 37: "snare", 38: "snare", 39: "snare", 40: "snare", 42: "hat", 44: "hat", 46: "hat"}
    onset_times = [(o[0], set(o[1].split("+"))) for o in onsets]
    out = {}
    for t in meta["tracks"]:
        if t.get("mute") or not t["notes"]:
            continue
        row = {}
        for s in sections:
            a_beat, b_beat = bars[s["from"]]["beat"], bars[s["to"]]["beat"] + bars[s["to"]]["beats"]
            notes = [n for n in t["notes"] if a_beat <= n[0] < b_beat]
            if t["drums"]:
                notes = [n for n in notes if n[2] in kinds]
            if len(notes) < 3:
                continue
            found = 0
            for beat, dur, key, _ in notes:
                a, b = grid.seconds(beat), grid.seconds(beat + dur)
                if t["drums"]:
                    found += any(abs(ts - a) < .05 and kinds[key] in ks for ts, ks in onset_times)
                else:
                    need = min(.1, .4 * (b - a))
                    found += any(min(b, e) - max(a, st) >= need for st, e in by_key.get(key, ()))
            row[s["name"]] = round(found / len(notes), 2)
        if row:
            out[t["name"]] = row
    return out


def _stems(folder, sections, bars, grid, mix_frames, index, fps, per_bar, min_bpm, max_bpm, voices):
    """Each stem's level against the mix per section (how far under the mix it sits) and its own notes and hits (for the score)."""
    files = sorted(folder.glob("*.wav"))
    if not files:
        raise ListenError(f"--stems: no WAV files in {folder}")
    out = {}
    for f in files:
        raw = engine.listen(f, per_bar, min_bpm, max_bpm, voices=voices)
        frames = raw["frames"]
        row = {}
        for s in sections:
            a, b = int(s["seconds"][0] * fps), int(math.ceil(s["seconds"][1] * fps))
            level = _power_mean([r[index["rmsDb"]] for r in frames[a:b]])
            mix = _power_mean([r[index["rmsDb"]] for r in mix_frames[a:b]])
            if level is not None and mix is not None and level > -70:
                played = sum(1 for o in raw["onsets"] if s["seconds"][0] <= o[0] < s["seconds"][1])
                row[s["name"]] = {"levelDb": level, "underMixDb": round(mix - level, 1), "onsets": played,
                                  "bars": s["bars"][1] - s["bars"][0] + 1, "brightHz": _weighted(frames[a:b], index, "centroidHz", 0)}
        struck = sum(1 for o in raw["onsets"] if o[1] != "tonal")
        drums = bool(re.search(r"drum|perc|kit|beat|드럼", f.stem, re.I)) or struck >= max(4, .7 * len(raw["onsets"]))
        out[f.stem] = {"sections": row, "notes": [dict(zip(raw["noteFields"], n)) for n in raw["notes"]], "onsets": raw["onsets"], "drums": drums}
    return out


def _tuning(notes):
    """How far the transcribed notes sit from A = 440 Hz equal temperament (velocity-weighted median of their cents)."""
    values = sorted((n["cents"], n["velocity"] * (n["end"] - n["start"])) for n in notes if n["end"] - n["start"] >= .15)
    total = sum(w for _, w in values)
    if total <= 0 or len(values) < 8:
        return None
    acc = 0.0
    for cents, w in values:
        acc += w
        if acc >= total / 2:
            spread = _median([abs(c - cents) for c, _ in values])
            return {"centsFromA440": round(cents), "spreadCents": round(spread or 0)}
    return None


# ---------- score estimate ----------

def transcribe(notes, onsets, grid, bars, per_bar, division, key_text, bpm, title, stems=None):
    """Transcribed notes as an editable spec: quantized to 1/division beat, split into melody (the top line), harmony, bass (the
    lowest line below E3) and drums (onsets of each kind), or one track per stem. Bar 1 of the spec is the first bar of the audio."""
    q = 1.0 / division
    origin = bars[0]["beat"]

    def place(start, end):
        a = round((grid.beat(start) - origin) / q) * q
        b = round((grid.beat(end) - origin) / q) * q
        return max(0.0, a), max(q, b - a)

    tracks, lines = {}, {}
    if stems:
        for name, stem in stems.items():
            safe = re.sub(r"[^\w\- ]+", "", name).strip() or "stem"
            if stem["drums"]:
                lines[safe] = _drum_line(stem["onsets"], place, q)
                tracks[safe] = {"instrument": "drums"}
            else:
                lines[safe] = _quantized(stem["notes"], place)
                median = _median([n[2] for n in lines[safe]]) or 60
                tracks[safe] = {"instrument": "bass" if median < 48 else "keys", "layer": "Bass" if median < 48 else "Melody"}
    else:
        placed = _quantized(notes, place)
        bass, melody, harmony = _roles(placed)
        lines = {"melody": melody, "harmony": harmony, "bass": bass, "drums": _drum_line(onsets, place, q)}
        tracks = {"melody": {"instrument": "lead", "layer": "Melody"}, "harmony": {"instrument": "keys", "layer": "Harmony", "gain": .5},
                  "bass": {"instrument": "bass", "layer": "Bass"}, "drums": {"instrument": "drums"}}
    lines = {k: v for k, v in lines.items() if v}
    tracks = {k: v for k, v in tracks.items() if k in lines}
    used = {t["instrument"] for t in tracks.values()}
    instruments = {alias: inst for alias, inst in (("lead", "synth:square-lead"), ("keys", "synth:epiano"), ("bass", "synth:saw-bass"),
                                                   ("drums", "synth:drum-kit")) if alias in used}
    spec = {"title": f"{title} (transcribed)", "bpm": round(bpm, 2), "meter": int(per_bar) if float(per_bar).is_integer() else per_bar,
            "instruments": instruments, "tracks": tracks,
            "notes": {name: " | ".join(f"{b:g} {d:g} {_pitch(k, name, tracks)} @{v:g}" for b, d, k, v in line) for name, line in lines.items()}}
    if key_text:
        spec["key"] = key_text
    chords = [b["chord"] or "?" for b in bars]
    spec["chords"] = [{"bar": i + 1, "chord": c} for i, c in enumerate(chords) if c != "?" and (i == 0 or chords[i - 1] != c)]
    counts = {name: len(line) for name, line in lines.items()}
    return {"spec": spec, "tracks": counts, "grid": f"1/{division} beat", "bar1": {"audioBar": bars[0]["bar"], "seconds": bars[0].get("start", 0.0)},
            "progression": _progression(chords),
            "note": "an estimate from the mix: the melody is the top line, chords and dense parts lose notes, repeated notes may merge, "
                    "instruments are placeholders; check it against the audio and fix by hand"}


def _pitch(key, track, tracks):
    return key if tracks[track]["instrument"] == "drums" else note_name(key)


def _quantized(notes, place):
    out = {}
    for n in notes:
        a, d = place(n["start"], n["end"])
        k = (a, n["key"])
        if k not in out or out[k][1] < d:
            out[k] = [a, d, n["key"], round(min(1.0, max(.1, n["velocity"])), 2)]
    return sorted(out.values())


def _roles(placed):
    """(bass, melody, harmony): bass = the lowest note below E3 at each start, melody = the highest note at or above G3 at each start
    unless it is a held chord tone (2+ beats with two or more notes starting with it), harmony = the rest. Lines are made monophonic."""
    groups = {}
    for n in placed:
        groups.setdefault(n[0], []).append(n)
    bass, melody, harmony = [], [], []
    for start in sorted(groups):
        group = sorted(groups[start], key=lambda n: n[2])
        rest = list(group)
        if group[0][2] < 52:
            bass.append(group[0])
            rest.remove(group[0])
        top = rest[-1] if rest else None
        if top is not None and top[2] >= 55 and not (top[1] >= 2 and len(rest) >= 3):
            melody.append(top)
            rest.remove(top)
        harmony.extend(rest)
    for line in (bass, melody):
        for a, b in zip(line, line[1:]):
            a[1] = max(min(a[1], b[0] - a[0]), 1e-9) if b[0] > a[0] else a[1]
    return bass, melody, sorted(harmony)


def _drum_line(onsets, place, q):
    out = {}
    for o in onsets:
        for kind in o[1].split("+"):
            if kind in DRUM_NAMES:
                a, _ = place(o[0], o[0])
                out[(a, kind)] = [a, q, kind, round(.4 + .6 * min(1.0, o[2] * 1.5), 2)]
    names = {"kick": 36, "snare": 38, "hat": 42}
    return [[a, d, k, v] for a, d, k, v in sorted(out.values(), key=lambda n: (n[0], names[n[2]]))]


def write_score(transcription, folder, slug):
    """transcription.json (the spec), .mid and .musicxml through the normal compiler and exporters."""
    from . import midi, musicxml, spec as specs
    folder.mkdir(parents=True, exist_ok=True)
    spec_path = folder / f"{slug}.transcribed.json"
    # Notation needs no sampler. Compile placeholders, then save the editable performance with the new palette.
    _, meta = specs.compile(json.loads(json.dumps(transcription["spec"])), spec_dir=folder, auto_fetch=False)
    palette = {"lead": "silk-lead", "keys": "willow-piano", "bass": "finger-bass", "drums": "gm-kit"}
    data = dict(transcription["spec"])
    data["instruments"] = {k: "orchard:" + palette[k] if k in palette else v for k, v in data["instruments"].items()}
    spec_path.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    files = {"spec": str(spec_path), "midi": str(folder / f"{slug}.transcribed.mid"), "musicxml": str(folder / f"{slug}.transcribed.musicxml")}
    midi.write(Path(files["midi"]), meta)
    warnings = musicxml.write(Path(files["musicxml"]), meta)
    return files, meta["warnings"] + warnings


# ---------- zoom ----------

def _zoom(bars, which, grid, notes, onsets, per_bar, division):
    """Bars A-B in detail: drum steps (x = hit, one character per 1/division beat), the notes heard (beat in the bar, length, pitch)."""
    first, _, last = str(which).partition("-")
    lo, hi = int(first), int(last or first)
    out = []
    for b in bars:
        if not lo <= b["bar"] <= hi:
            continue
        steps = int(round(b["beats"] * division))
        grids = {d: ["."] * steps for d in DRUM_NAMES}
        for o in onsets:
            if b["start"] - EARLY <= o[0] < b["end"] - EARLY:
                step = max(0, int(round((grid.beat(o[0]) - b["beat"]) * division)))
                for kind in o[1].split("+"):
                    if kind in grids and 0 <= step < steps:
                        grids[kind][step] = "x"
        heard = []
        for n in notes:
            if b["start"] <= n["start"] < b["end"]:
                at = max(0.0, grid.beat(n["start"]) - b["beat"])
                length = max(1, round((grid.beat(n["end"]) - grid.beat(n["start"])) * division)) / division
                off = "" if abs(n["cents"]) < 15 else " ({:+.0f}c)".format(n["cents"])
                heard.append(f"{round(at * division) / division:g} {length:g} {note_name(n['key'])}{off}")
        out.append({"bar": b["bar"], "time": _clock(b["start"]), "chord": b["chord"], "levelDb": b["levelDb"], "energy": b["energy"],
                    "drums": {d: "".join(g) for d, g in grids.items() if "x" in g}, "notes": heard})
    return out


# ---------- findings ----------

def _where(s):
    return {"section": s["name"], "bars": s["bars"], "time": s["time"]}


def _findings(bars, sections, audibility, stems, tempo, tuning, from_spec, layers=None):
    """What to look at, most important first: each with where, what was measured, and spec levers that change it."""
    out = []
    def add(priority, where, aspect, finding, evidence, levers):
        out.append({"priority": priority, "where": where, "aspect": aspect, "finding": finding, "evidence": evidence, "try": levers})

    names = [s["name"] for s in sections]
    lifts = [s for s in sections if LIFT_NAMES.search(s["name"]) or s.get("guess") in ("chorus", "peak")]
    for s in lifts:
        i = names.index(s["name"])
        if i == 0:
            continue
        into = s.get("into") or {}
        if into.get("energy", 0) < 1.5 and into.get("levelDb", 0) < 1.5:
            add(1, _where(s), "lift", f"'{s['name']}' barely lifts from '{sections[i - 1]['name']}' (energy {into.get('energy', 0):+.1f}, "
                f"level {into.get('levelDb', 0):+.1f} dB, density {into.get('onsetsPerBeat', 0):+.2f}/beat, width {into.get('width', 0):+.2f})",
                into, ["add a layer only here (pad, octave-doubled lead, strings) or thin the section before it",
                       "busier drums here: hats in 16ths, open hat or crash on bar 1, a fill into it",
                       "lead a 3rd-octave higher than the verse", "wider: pan doubled parts apart, chorus/reverb sends up",
                       "masterAutomation volume a few dB lower before it, back to 0 at its first bar"])
    if len(sections) >= 3:
        energies = [s["energy"] for s in sections]
        if max(energies) - min(energies) < 2:
            add(2, {"section": "all"}, "arc", f"every section has about the same energy ({min(energies)}-{max(energies)} of 10): the song has no build",
                {"energy": energies}, ["take parts out of the first verse/intro", "save one layer (or the drums) for the chorus",
                                       "a breakdown before the last chorus"])
        top = energies.index(max(energies))
        if len(sections) >= 4 and top <= 1 and not LIFT_NAMES.search(sections[top]["name"]):
            add(3, _where(sections[top]), "arc", f"the most energetic part is '{sections[top]['name']}', early in the song; later sections do not top it",
                {"energy": energies}, ["make the last chorus the biggest moment (extra layer, key change, higher lead)", "pull the early section back"])
    # repetition: runs of bars that sound like earlier ones
    run = []
    for b in bars + [None]:
        if b is not None and b["sameAs"] is not None:
            run.append(b)
            continue
        if len(run) >= 8:
            add(3, {"bars": [run[0]["bar"], run[-1]["bar"]], "time": [_clock(run[0]["start"]), _clock(run[-1]["end"])]}, "repetition",
                f"bars {run[0]['bar']}-{run[-1]['bar']} sound almost the same as earlier bars ({len(run)} bars in a row)",
                {"sameAs": [r["sameAs"] for r in run][:16]},
                ["change something every 4-8 bars: a fill, a counter-melody, drop or add one part, a different bass rhythm",
                 "vary the melody's second half (craft.py's rules in songwriting.md)"])
        run = []
    # level jumps and holes inside the song
    levels = [b["levelDb"] for b in bars if b["levelDb"] is not None]
    median = _median(levels) if levels else None
    starts = {s["from"] for s in sections}
    for i in range(1, len(bars) - 1):
        a, b = bars[i - 1], bars[i]
        if a["levelDb"] is None or b["levelDb"] is None:
            continue
        jump = b["levelDb"] - a["levelDb"]
        if abs(jump) >= 6 and i not in starts:
            add(2, {"bars": [a["bar"], b["bar"]], "time": [_clock(a["start"]), _clock(b["end"])]}, "jump",
                f"level {'jumps up' if jump > 0 else 'drops'} {abs(jump):.1f} dB from bar {a['bar']} to {b['bar']} inside a section",
                {"levelDb": [a["levelDb"], b["levelDb"]]}, ["check the parts entering/leaving there; ramp with automation if it is meant"])
        if median is not None and b["levelDb"] < median - 15:
            add(4, {"bars": [b["bar"], b["bar"]], "time": [_clock(b["start"]), _clock(b["end"])]}, "gap",
                f"bar {b['bar']} is nearly silent ({b['levelDb']} dB, the song's median is {median} dB)", {"levelDb": b["levelDb"]},
                ["fine if it is a break; otherwise something stopped early (a section without the parts, a short pattern)"])
    # buried parts (with a spec)
    for track, row in (audibility or {}).items():
        for section, share in row.items():
            limit = .25 if (layers or {}).get(track) == "Harmony" else .5     # pads and comping may blend; a lead or bass should not
            if share < limit:
                add(1 if share < .3 else 2, _where(sections[names.index(section)]), "audibility",
                    f"'{track}' is hard to pick out in '{section}': {round(share * 100)} % of its notes are found in the mix",
                    {"found": share}, [f"'{track}' gain up 2-4 dB or the competing tracks down", "move it an octave away from the parts in its range",
                                       "cut the others where it lives (effects EqMidDb / LowPassHz) or pan them apart",
                                       "a brighter or more percussive sound for it"])
    for name, stem in (stems or {}).items():
        for section, row in stem["sections"].items():
            if row["underMixDb"] > 18 and row["onsets"] >= row["bars"]:       # playing there (not a reverb tail) yet far under the mix
                add(3, _where(sections[names.index(section)]), "audibility", f"stem '{name}' sits {row['underMixDb']} dB under the mix in '{section}'",
                    row, [f"raise '{name}' or take it out where it is not heard"])
    # tone across sections
    if len(sections) >= 2:
        sharp = _mean([b["sharpness"] for b in bars])
        low_mid = [((s["bands"]["low"] or -90) - (s["bands"]["mid"] or -90)) for s in sections]
        song_bands = {band: _power_mean([b["bands"][band] for b in bars]) for band in ("low", "mid")}
        typical = round((song_bands["low"] or -90) - (song_bands["mid"] or -90), 1)
        for s, lm in zip(sections, low_mid):
            if s["sharpness"] is not None and sharp is not None and s["sharpness"] > sharp + .35:
                add(3, _where(s), "tone", f"'{s['name']}' is sharper (harsher) than the rest ({s['sharpness']} vs {sharp} acum)",
                    {"sharpness": s["sharpness"], "bands": s["bands"]}, ["lowpass or darker sounds on the bright parts", "fewer hats / softer cymbals"])
            if lm > typical + 6:
                add(3, _where(s), "tone", f"'{s['name']}' is much heavier in the lows than the rest (low-mid {lm:+.1f} dB vs {typical:+.1f})",
                    {"bands": s["bands"]}, ["bass/kick gain down here, or high-pass the pads"])
            elif lm < typical - 8 and s["energy"] >= _mean([x["energy"] for x in sections], 1):   # quiet sections may be thin on purpose
                add(3, _where(s), "tone", f"'{s['name']}' loses its low end (low-mid {lm:+.1f} dB vs {typical:+.1f})",
                    {"bands": s["bands"]}, ["keep bass or kick going, or let it be the deliberate thin part"])
    if not from_spec:
        if tuning and abs(tuning["centsFromA440"]) >= 20:
            add(2, {"section": "all"}, "tuning", f"the recording sits {tuning['centsFromA440']:+d} cents from A440",
                tuning, ["tune parts added to it by the same amount (instrument tune / transpose in cents)"])
        if tempo.get("confidence", 1) < .5 and tempo.get("source") == "detected":
            add(1, {"section": "all"}, "beat", "no steady beat was found: bars, sections and the score's rhythm are guesses", tempo,
                ["give the right --beats-per-bar and --min/--max BPM, or line the score up by ear"])
    out.sort(key=lambda f: f["priority"])
    return out


# ---------- sounds (effects, one-shots) ----------

def _sound(raw, index, wav):
    """A short sound or a recording without a beat: envelope, tone and pitch, and findings for effects work."""
    frames, env = raw["frames"], raw["envelope"]
    sounding = [f for f in frames if f[index["rmsDb"]] > (env.get("peakDb", -90) - 40)] or frames
    bands = {b: _power_mean([f[index[b]] for f in sounding]) for b in BANDS}
    notes = [dict(zip(raw["noteFields"], n)) for n in raw["notes"]]
    pitch = None
    if notes:
        main = max(notes, key=lambda n: (n["end"] - n["start"]) * n["velocity"])
        pitch = {"note": note_name(main["key"]), "cents": main["cents"], "notes": len(notes)}
    tone = {"sharpness": _weighted(sounding, index, "sharpness"), "brightHz": _weighted(sounding, index, "centroidHz", 0),
            "noisiness": _weighted(sounding, index, "flatness"), "tonal": _mean([f[index["tonal"]] for f in sounding], 3),
            "width": _mean([f[index["width"]] for f in sounding]), "loudness": _mean([f[index["loudness"]] for f in sounding], 1), "bands": bands}
    findings = []
    def add(aspect, finding, levers):
        findings.append({"aspect": aspect, "finding": finding, "try": levers})
    if not env.get("silent"):
        if env["attackMs"] > 40:      # (the envelope is measured in 2 ms steps: 0 means under 2 ms)
            add("attack", f"soft attack ({env['attackMs']:.0f} ms to full level): it fades in rather than hits",
                ["for an impact: a short transient layer (click, noise burst) at the start", "shorter attack / trim the start"])
        elif env["attackMs"] < 3:
            add("attack", "instant attack (under 3 ms): clicky and present; right for hits and UI, harsh if it repeats fast", ["a 2-5 ms fade-in to soften it"])
        if env["tailSeconds"] > 2.5:
            add("tail", f"long tail ({env['tailSeconds']:.1f} s from the peak to -40 dB): repeated quickly it will smear", ["shorter release or reverb"])
        low, mid = bands["low"] or -120, bands["mid"] or -120
        if low < mid - 15:
            add("weight", f"little low end (20-120 Hz {low} dB vs 500-2k {mid} dB): light and small; fine for UI, thin for an impact or explosion",
                ["for weight: a low layer (sub thump, pitched-down copy)"])
        if (tone["sharpness"] or 0) > 2.2:
            add("tone", f"sharp/piercing (sharpness {tone['sharpness']} acum)", ["low-pass or EQ down 3-8 kHz", "a darker source"])
        elif (tone["sharpness"] or 9) < 1.0:
            add("tone", f"soft/dull top (sharpness {tone['sharpness']} acum): gentle, may not cut through a mix", ["more highs, a bright transient layer"])
        if env["crestDb"] > 20:
            add("dynamics", f"very peaky ({env['crestDb']} dB crest): loud click, quiet body", ["compress or saturate the body"])
    return {"ok": True, "file": str(wav), "kind": "sound", "seconds": raw["seconds"], "envelope": env, "tone": tone, "pitch": pitch,
            "onsets": len(raw["onsets"]), "findings": findings}


# ---------- comparing two listens ----------

def changes(previous, current):
    """Section by section (by name), what moved between an earlier listen.json and this one."""
    try:
        old = previous if isinstance(previous, dict) else json.loads(Path(previous).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ListenError(f"--compare: cannot read {previous}: {error}")
    old_sections = {s["name"]: s for s in old.get("sections", [])}
    out = []
    for s in current.get("sections", []):
        o = old_sections.get(s["name"])
        if not o:
            continue
        delta = {}
        for key, digits in (("energy", 1), ("levelDb", 1), ("brightHz", 0), ("sharpness", 2), ("width", 2), ("onsetsPerBeat", 2)):
            if o.get(key) is not None and s.get(key) is not None and round(s[key] - o[key], digits):
                delta[key] = round(s[key] - o[key], digits)
        for track, row in (current.get("audibility") or {}).items():
            before = (old.get("audibility") or {}).get(track, {}).get(s["name"])
            if before is not None and row.get(s["name"]) is not None and abs(row[s["name"]] - before) >= .05:
                delta.setdefault("found", {})[track] = round(row[s["name"]] - before, 2)
        if delta:
            out.append({"section": s["name"], **delta})
    gone = [f["finding"] for f in old.get("findings", []) if f["finding"] not in {g["finding"] for g in current.get("findings", [])}]
    return {"sections": out, "resolved": gone[:10]}
