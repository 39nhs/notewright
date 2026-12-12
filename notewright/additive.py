"""Instruments defined by numbers: a voice is a list of partials with their own decays, an envelope, and optional unison, drive,
vibrato, pitch sweep and noise. The built-in `synth:score-*` set and `instruments synth <voice.json>` both render through here.
Standard library only, deterministic (noise comes from a seed); no recording is used, so a rendered voice carries no license.

A voice (JSON object; only "partials", "harmonics" or "noise" is needed, times are seconds, taus are the time to fall to 1/e):
  "partials"   [[ratio, level, tau], ...]   ratio x the note; tau 0 or left out = the partial does not fade by itself
  "harmonics"  {"count": 12, "rolloff": 0.89, "even": 0.68}   partials 1..count at 1/h^rolloff, even ones scaled (with "partials": both)
  "stiffness"  0.000035    string inharmonicity: partial r sounds at r x (1 + stiffness x r^2)
  "unison"     [[ratio, level], ...]        detuned copies of every partial; default [[1, 1]]
  "drive"      1.7         tanh saturation of the summed partials, before the envelope (a distorted tone, fuller when higher)
  "attack"     0.003       time constant of the rise
  "decay"      {"tau": 0.4, "fast": 0.077, "fastShare": 0.32, "highs": 830}   envelope: a fast part and a slow one; with "highs"
               the slow part fades faster up the keyboard (its rate grows by note Hz / highs per second, like a real string)
  "shape"      [[second, level], ...]       drawn envelope, multiplied in (swells, fades)
  "vibrato"    {"hz": 5.3, "depth": 0.035, "delay": 0.17}   depth in cycles of the fundamental
  "sweep"      [[cycles, tau], ...]         extra cycles at the start: the pitch falls onto the note (drum heads)
  "glide"      [[second, ratio], ...]       drawn pitch curve, as a ratio of the note
  "noise"      [{"highpass": 1300, "level": 0.25, "tau": 0.05}, ...]
  "level"      1           level against the other voices of a kit
  "pitch"      56          fixed Hz (a drum piece); a melodic voice follows the key
  "seconds", "release", "range": [low, high], "every": 3 (semitones between rendered keys), "name", "tags", "description"
"""
import math
import random
from itertools import accumulate, repeat
from operator import mul

RATE = 44100
SILENCE = 10.0  # taus until a sound counts as over (-87 dB)
KEYS = {"partials", "harmonics", "stiffness", "unison", "drive", "attack", "decay", "shape", "vibrato", "sweep", "glide", "noise", "level",
        "pitch", "seconds", "release", "range", "every", "name", "tags", "description", "kind", "keys"}


class VoiceError(ValueError):
    pass


def _number(value, what, low=None, high=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise VoiceError(f"{what} must be a number, not {value!r}")
    if (low is not None and value < low) or (high is not None and value > high):
        raise VoiceError(f"{what} must be {low} to {high}, not {value}" if high is not None else f"{what} must be at least {low}, not {value}")
    return float(value)


def _rows(value, what, least, most):
    if not isinstance(value, (list, tuple)) or not value:
        raise VoiceError(f"{what} must be a list of rows, e.g. {'[[1, 1, 0.4], [2, 0.5, 0.2]]' if most == 3 else '[[0, 1], [0.5, 0]]'}")
    for row in value:
        if not isinstance(row, (list, tuple)) or not least <= len(row) <= most:
            raise VoiceError(f"each row of {what} has {least}{'' if least == most else ' to ' + str(most)} numbers, not {row!r}")
        for x in row:
            _number(x, what)
    return [tuple(float(x) for x in row) for row in value]


def _curve(value, what):
    rows = _rows(value, what, 2, 2)
    if any(b[0] <= a[0] for a, b in zip(rows, rows[1:])):
        raise VoiceError(f"{what}: the seconds must go up")
    return rows


def _section(voice, name, keys):
    value = voice.get(name)
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) - set(keys):
        raise VoiceError(f"'{name}' is an object with {', '.join(keys)}, not {value!r}")
    return value


def check(voice):
    """Raises VoiceError with what to write instead; returns the voice."""
    if not isinstance(voice, dict):
        raise VoiceError("a voice is a JSON object, e.g. {\"partials\": [[1, 1, 0.8], [2, 0.5, 0.3]]}")
    unknown = sorted(set(voice) - KEYS)
    if unknown:
        raise VoiceError(f"unknown voice key {unknown[0]!r} (known: {', '.join(sorted(KEYS))})")
    if voice.get("kind") == "drums" or "keys" in voice:
        pieces = voice.get("keys")
        if not isinstance(pieces, dict) or not pieces:
            raise VoiceError('a drum kit voice has "keys": {"36": {voice}, "38": {voice}}')
        for key, piece in pieces.items():
            if not str(key).isdigit() or int(key) > 127:
                raise VoiceError(f"drum key {key!r} is not a MIDI key (0 to 127)")
            if not isinstance(piece, dict) or "keys" in piece:
                raise VoiceError(f"drum key {key}: a voice object, not {piece!r}")
            check(piece)
            if "pitch" not in piece and ("partials" in piece or "harmonics" in piece):
                raise VoiceError(f'drum key {key}: give its "pitch" in Hz')
        return voice
    if not any(k in voice for k in ("partials", "harmonics", "noise")):
        raise VoiceError('a voice needs "partials", "harmonics" or "noise"')
    for row in _rows(voice["partials"], "partials", 2, 3) if "partials" in voice else []:
        if row[0] <= 0 or (len(row) == 3 and row[2] < 0):
            raise VoiceError(f"partial {list(row)}: the ratio is above 0 and the tau 0 (none) or more")
    h = _section(voice, "harmonics", ("count", "rolloff", "even"))
    if h is not None:
        _number(h.get("count", 8), "harmonics.count", 1, 128)
        _number(h.get("rolloff", 1), "harmonics.rolloff", 0, 6)
        _number(h.get("even", 1), "harmonics.even", 0, 4)
    if "unison" in voice and any(r <= 0 for r, _ in _rows(voice["unison"], "unison", 2, 2)):
        raise VoiceError("unison ratios are above 0")
    for name in ("shape", "glide"):
        if name in voice and any(v < 0 for _, v in _curve(voice[name], name)):
            raise VoiceError(f"{name}: levels and ratios are 0 or more")
    if "sweep" in voice and any(tau <= 0 for _, tau in _rows(voice["sweep"], "sweep", 2, 2)):
        raise VoiceError("sweep rows are [cycles, tau] with a tau above 0")
    _number(voice.get("stiffness", 0), "stiffness", 0, .01)
    _number(voice.get("drive", 0), "drive", 0, 100)
    _number(voice.get("attack", 0), "attack", 0, 10)
    _number(voice.get("release", .3), "release", 0, 30)
    _number(voice.get("level", 1), "level", 0, 100)
    _number(voice.get("seconds", 3), "seconds", .01, 30)
    if "pitch" in voice:
        _number(voice["pitch"], "pitch", 1, 20000)
    every = voice.get("every", 3)
    if isinstance(every, bool) or not isinstance(every, int) or not 1 <= every <= 24:
        raise VoiceError(f"every must be a whole number of semitones, 1 to 24, not {every!r}")
    span = voice.get("range", [36, 96])
    if not (isinstance(span, (list, tuple)) and len(span) == 2 and all(isinstance(k, int) and not isinstance(k, bool) and 0 <= k <= 127 for k in span) and span[0] <= span[1]):
        raise VoiceError(f"range is [low, high] in MIDI keys, not {span!r}")
    d = _section(voice, "decay", ("tau", "fast", "fastShare", "highs"))
    if d is not None:
        for name in ("tau", "fast", "highs"):
            if name in d and _number(d[name], "decay." + name) <= 0:
                raise VoiceError(f"decay.{name} must be above 0")
        _number(d.get("fastShare", .5), "decay.fastShare", 0, 1)
    v = _section(voice, "vibrato", ("hz", "depth", "delay"))
    if v is not None:
        _number(v.get("hz", 5), "vibrato.hz", .01, 50)
        _number(v.get("depth", .03), "vibrato.depth", 0, 10)
        _number(v.get("delay", 0), "vibrato.delay", 0, 10)
    noise = voice.get("noise")
    if noise is not None:
        if not isinstance(noise, list) or not noise:
            raise VoiceError('noise is a list: [{"highpass": 1300, "level": 0.25, "tau": 0.05}]')
        for row in noise:
            if not isinstance(row, dict) or set(row) - {"highpass", "level", "tau"}:
                raise VoiceError(f"a noise row has highpass, level and tau, not {row!r}")
            _number(row.get("highpass", 20), "noise.highpass", 10, 18000)
            _number(row.get("level", 1), "noise.level", 0, 100)
            if _number(row.get("tau", .1), "noise.tau") <= 0:
                raise VoiceError("noise.tau must be above 0")
    return voice


def partials(voice):
    """Every partial as (ratio, level, tau, detuned copy), harmonics and stiffness worked in; it sounds at ratio x copy x the note."""
    rows = [(r[0], r[1], r[2] if len(r) > 2 else 0.0) for r in voice.get("partials", ())]
    h = voice.get("harmonics")
    if h is not None:
        roll, even = h.get("rolloff", 1), h.get("even", 1)
        rows += [(k, (even if k % 2 == 0 else 1) / k ** roll, 0.0) for k in range(1, int(h.get("count", 8)) + 1)]
    stiff = voice.get("stiffness", 0)
    return [(r * (1 + stiff * r * r), a * g, tau, u) for r, a, tau in rows for u, g in voice.get("unison", [(1, 1)])]


def _highpass(signal, cutoff, rate):
    """Second-order Butterworth high-pass."""
    k = math.tan(math.pi * cutoff / rate)
    n = 1 / (1 + math.sqrt(2) * k + k * k)
    a1, a2 = 2 * (k * k - 1) * n, (1 - math.sqrt(2) * k + k * k) * n
    x1 = x2 = y1 = y2 = 0.0
    out = []
    for x in signal:
        y = n * (x - 2 * x1 + x2) - a1 * y1 - a2 * y2
        x2, x1, y2, y1 = x1, x, y1, y
        out.append(y)
    return out


def _fade(tau, n, rate, start=1.0):
    return accumulate(repeat(math.exp(-1 / (tau * rate)), n - 1), mul, initial=start)


def _points(rows, n, rate):
    """A drawn curve per sample, straight between its points and flat outside them."""
    out, k = [], 0
    for i in range(n):
        t = i / rate
        while k < len(rows) and rows[k][0] <= t:
            k += 1
        if k == 0:
            out.append(rows[0][1])
        elif k == len(rows):
            out.append(rows[-1][1])
        else:
            (t0, v0), (t1, v1) = rows[k - 1], rows[k]
            out.append(v0 + (v1 - v0) * (t - t0) / (t1 - t0))
    return out


def _phase(voice, freq, n, rate):
    """Cycles of the fundamental per sample, or None when the pitch stands still (the fast way below works then)."""
    vibrato, sweep, glide = voice.get("vibrato"), voice.get("sweep"), voice.get("glide")
    if not vibrato and not sweep and not glide:
        return None
    if glide:
        out = list(accumulate((freq * r / rate for r in _points(glide, n - 1, rate)), initial=0.0)) if n > 1 else [0.0]
    else:
        out = [freq * i / rate for i in range(n)]
    for cycles, tau in sweep or ():
        out = [p + cycles * (1 - e) for p, e in zip(out, _fade(tau, n, rate))]
    if vibrato:
        hz, depth, delay = vibrato.get("hz", 5), vibrato.get("depth", .03), vibrato.get("delay", 0)
        rise = _fade(delay, n, rate) if delay else repeat(0.0)
        out = [p + depth * math.sin(2 * math.pi * hz * i / rate) * (1 - e) for i, (p, e) in enumerate(zip(out, rise))]
    return out


def _waves(voice, rows, phase, rate):
    """Partials on a moving phase. Steady whole-number partials of one detuned copy are one waveform read from a table."""
    out = [0.0] * len(phase)
    plain = {} if not voice.get("stiffness") else None
    for ratio, level, tau, copy in rows:
        if plain is not None and not tau and ratio == int(ratio):
            plain.setdefault(copy, []).append((int(ratio), level))
            continue
        w, sin = 2 * math.pi * ratio * copy, math.sin
        wave = (sin(w * p) for p in phase)
        out = [o + level * x for o, x in zip(out, wave)] if not tau else [o + e * x for o, e, x in zip(out, _fade(tau, len(phase), rate, level), wave)]
    for copy, harmonics in (plain or {}).items():
        size = 4096
        table = [sum(a * math.sin(2 * math.pi * k * i / size) for k, a in harmonics) for i in range(size + 1)]
        step = copy * size
        for i, p in enumerate(phase):
            x = p * step
            whole = math.floor(x)
            k = whole % size
            out[i] += table[k] + (table[k + 1] - table[k]) * (x - whole)
    return out


def render(voice, freq, seconds=None, seed=59, rate=RATE):
    """The voice at one pitch, as floats (not normalized: a voice's keys keep their balance)."""
    freq = voice.get("pitch", freq)
    n = max(2, int(round((seconds or voice.get("seconds", 3)) * rate)))
    d = voice.get("decay") or {}
    slow = (1 / d["tau"] if "tau" in d else 0.0) + (freq / d["highs"] if "highs" in d else 0.0)
    if slow and not voice.get("noise"):
        n = min(n, max(2, int(SILENCE / slow * rate)))  # a high key is over long before a low one: no file of silence
    drive = voice.get("drive", 0)
    top = rate / 6 if drive else rate * .45  # saturation makes 3rd-order products: leave them room below half the rate
    highest = max((r for _, r in voice.get("glide") or ()), default=1)
    rows = [row for row in partials(voice) if row[1] and (row[0] * freq * highest < top or row[0] <= 1)]
    phase = _phase(voice, freq, n, rate)
    out = [0.0] * n if phase is None else _waves(voice, rows, phase, rate)
    for r, a, tau, copy in rows if phase is None else ():
        # A turning complex number: one multiplication per sample gives the sine and its decay together.
        w = 2 * math.pi * freq * r * copy / rate
        turn, length = complex(math.cos(w), math.sin(w)), n
        if tau:
            turn *= math.exp(-1 / (tau * rate))
            length = min(n, max(1, int(SILENCE * tau * rate)))  # below -87 dB of where it started: the rest is nothing
        out[:length] = [o + z.imag for o, z in zip(out, accumulate(repeat(turn, length - 1), mul, initial=complex(a, 0)))]
    if drive:
        out = [math.tanh(drive * x) for x in out]
    if voice.get("attack"):
        out = [x * (1 - e) for x, e in zip(out, _fade(voice["attack"], n, rate))]
    if d:
        share = d.get("fastShare", .5) if "fast" in d else 0.0
        if slow:
            env = _fade(1 / slow, n, rate, 1 - share)
        else:
            env = repeat(1 - share, n)
        if share:
            env = (a + b for a, b in zip(env, _fade(d["fast"], n, rate, share)))
        out = [x * e for x, e in zip(out, env)]
    for i, row in enumerate(voice.get("noise") or ()):
        rng = random.Random(seed * 1000 + i)
        hiss = _highpass([rng.gauss(0, 1) for _ in range(n)], row.get("highpass", 20), rate)
        out = [x + y * e for x, y, e in zip(out, hiss, _fade(row.get("tau", .1), n, rate, row.get("level", 1)))]
    if voice.get("shape"):
        out = [x * s for x, s in zip(out, _points(voice["shape"], n, rate))]
    level = voice.get("level", 1)
    if level != 1:
        out = [x * level for x in out]
    fade = min(n // 2, int(.016 * rate))
    for i in range(fade):  # no click at the end of the file
        out[n - 1 - i] *= i / fade
    return out


def roots(voice):
    """Rendered keys with the keys each one plays: [(root, low, high), ...]; the outer ones reach to the ends of the keyboard."""
    low, high = voice.get("range", [36, 96])
    every = voice.get("every", 3)
    keys = list(range(low + min(every // 2, (high - low) // 2), high + 1, every)) or [low]
    out = []
    for i, key in enumerate(keys):
        out.append((key, 0 if i == 0 else (keys[i - 1] + key) // 2 + 1, 127 if i == len(keys) - 1 else (key + keys[i + 1]) // 2))
    return out


def peak(voice):
    """What a voice's files are divided by, so its keys (or a kit's pieces) keep their balance: the loudest piece of a kit, or the
    loudest of the lowest, middle and highest key."""
    if "keys" in voice:
        return max(max(abs(x) for x in render(piece, 440)) for piece in voice["keys"].values())
    keys = [k for k, _, _ in roots(voice)]
    return max(max(abs(x) for x in render(voice, hz(k), min(1.0, voice.get("seconds", 3)))) for k in {keys[0], keys[len(keys) // 2], keys[-1]})


def hz(key):
    return 440 * 2 ** ((key - 69) / 12)


# The set for hearing a corrected or written score: soft-edged, dry and in balance with each other.
SCORE = {
    "score-bells": {
        "description": "Soft glassy bells: slightly stretched partials, the high ones gone in a moment", "tags": ["bell", "bells", "mallet", "glass", "keys"],
        "partials": [[1, 1], [2.006, .36, .25], [.9991, .28], [3.992, .21, .0909], [5.42, .13, .037]],
        "attack": .002, "decay": {"tau": .4, "fast": .111, "fastShare": .52}, "seconds": 2.6, "release": .62, "range": [48, 103]},
    "score-lead": {
        "description": "Sustained lead of three slightly detuned layers with a late vibrato", "tags": ["lead", "melody", "synth", "sustained", "vibrato"],
        "partials": [[1, 1], [2, .19], [3, .33], [4, .13], [5, .18], [6, .08], [7, .08]], "unison": [[1, 1], [1.004, .47], [.996, .43]],
        "attack": .021, "decay": {"fast": .167, "fastShare": .28}, "vibrato": {"hz": 5.3, "depth": .035, "delay": .167},
        "seconds": 4.5, "release": .11, "range": [40, 93]},
    "score-guitar": {
        "description": "Short driven rhythm guitar: twelve harmonics, two strings, saturation", "tags": ["guitar", "rhythm", "electric", "drive", "backing"],
        "harmonics": {"count": 12, "rolloff": .89, "even": .68}, "unison": [[1, 1], [1.006, .73]], "drive": 1.7, "attack": .0031,
        "decay": {"tau": .345}, "seconds": 1.4, "release": .055, "range": [36, 81]},
    "score-piano": {
        "description": "Synthetic piano: stretched strings, high partials and high keys fade first", "tags": ["piano", "keys", "chords"],
        "partials": [[1, 1]] + [[k, a, round(1 / (.8 * (k - 1)), 4)] for k, a in ((2, .65), (3, .23), (4, .16), (5, .1), (6, .09), (7, .04), (8, .05))],
        "stiffness": .000035, "unison": [[1, .72], [1.0022, .28]], "attack": .0032,
        "decay": {"tau": 1.333, "fast": .077, "fastShare": .32, "highs": 830}, "seconds": 4.6, "release": .3, "range": [21, 108], "every": 4},
    "score-bass": {
        "description": "Round electric-style bass with its second harmonic forward, lightly saturated", "tags": ["bass", "electric bass", "synth"],
        "partials": [[1, .68], [2, .95], [3, .53], [4, .36], [5, .28]], "drive": 1, "attack": .0029, "decay": {"tau": .556},
        "seconds": 2.4, "release": .064, "range": [24, 66]},
    "score-pad": {
        "description": "Quiet sustained pad that swells in", "tags": ["pad", "sustained", "soft", "background"],
        "partials": [[1, 1], [.996, .5], [1.005, .3], [2, .2]], "attack": .167, "decay": {"tau": 1.25}, "seconds": 5.2, "release": .63,
        "range": [36, 93]},
    "score-blip": {
        "description": "Very short pluck for fast runs and rolls", "tags": ["pluck", "run", "roll", "short", "arpeggio"],
        "partials": [[1, 1], [2, .12]], "sweep": [[.15, .0033]], "attack": .0011, "decay": {"tau": .0313}, "seconds": .3, "release": .12,
        "range": [48, 94]},
    "score-drop": {
        "description": "Sub drop: one hit that falls about two and a half octaves (the fall is in the sound, add no bend)",
        "tags": ["sub drop", "drop", "fx", "bass", "impact"], "partials": [[1, 1]],
        "glide": [[0, 1], [.167, .775], [.333, .5925], [.5, .504], [.667, .4222], [.833, .3746], [1, .3541], [1.167, .3473], [1.333, .3337],
                  [1.5, .2792], [1.667, .2384], [1.833, .1635]],
        "attack": .0118, "shape": [[0, .22], [.167, .36], [.5, .42], [.667, .34], [.833, .28], [1, .19], [1.167, .15], [1.333, .085], [1.833, .018], [1.9, 0]],
        # Pitch-shifting one sample would also stretch the timed glide and its envelope.
        "seconds": 1.9, "release": 1.5, "range": [38, 62], "every": 1},
    "score-kit": {
        "description": "Compact drum kit: kick 36, rim 37, snare 38, clap 39, toms 41 45 48, closed hat 42, open hat 46, crash 49, ride 51", "kind": "drums",
        "tags": ["drums", "kit", "electronic"], "release": 3,
        "keys": {
            "36": {"name": "kick", "pitch": 56, "partials": [[1, 1]], "sweep": [[2.48, .01176], [.5, .00167]], "drive": 1.7,
                   "decay": {"tau": .0909}, "noise": [{"highpass": 5500, "level": .305, "tau": .00435}], "seconds": .4, "level": .59},
            "37": {"name": "rim", "pitch": 1750, "partials": [[1, .28], [1.3486, .18]], "decay": {"tau": .0111},
                   "noise": [{"highpass": 3200, "level": .11, "tau": .0111}], "seconds": .12},
            "38": {"name": "snare", "pitch": 202, "partials": [[1, .26, .0333]], "sweep": [[.68, .0125]],
                   "noise": [{"highpass": 1300, "level": .25, "tau": .0526}], "seconds": .34},
            "39": {"name": "clap", "noise": [{"highpass": 1100, "level": .3, "tau": .045}], "seconds": .25,
                   "shape": [[0, 1], [.009, .2], [.011, 1], [.02, .2], [.022, 1], [.25, 1]]},
            "41": {"name": "tom-low", "pitch": 92, "partials": [[1, .42], [1.59, .1, .06]], "sweep": [[.55, .03]], "decay": {"tau": .16},
                   "noise": [{"highpass": 900, "level": .05, "tau": .008}], "seconds": .7},
            "42": {"name": "hat-closed", "noise": [{"highpass": 7200, "level": .124, "tau": .0217}], "seconds": .15},
            "45": {"name": "tom-mid", "pitch": 124, "partials": [[1, .4], [1.59, .1, .05]], "sweep": [[.6, .026]], "decay": {"tau": .13},
                   "noise": [{"highpass": 1100, "level": .05, "tau": .007}], "seconds": .6},
            "46": {"name": "hat-open", "noise": [{"highpass": 7200, "level": .1, "tau": .0588}], "seconds": .4},
            "48": {"name": "tom-high", "pitch": 165, "partials": [[1, .37], [1.59, .1, .045]], "sweep": [[.65, .022]], "decay": {"tau": .11},
                   "noise": [{"highpass": 1300, "level": .05, "tau": .006}], "seconds": .5},
            "49": {"name": "crash", "noise": [{"highpass": 7200, "level": .17, "tau": .286}], "seconds": 2.3},
            "51": {"name": "ride", "pitch": 3150, "partials": [[1, .03, .25], [1.47, .022, .2], [2.09, .02, .16]],
                   "noise": [{"highpass": 6500, "level": .05, "tau": .02}, {"highpass": 9000, "level": .022, "tau": .3}], "seconds": 1.6}}},
}
