"""MML export for in-game performance in Mabinogi (PC and mobile) and Lost Ark.

Every spec track becomes one score: up to three single-note voices (melody, chord 1, chord 2), written as MML@melody,chord1,chord2;
— a Mabinogi scroll (one player each) or a Lost Ark track. Chords are spread over the voices (top notes first); voices beyond three
go to an extra score for the same track.

A track longer than the game allows is written in one of two ways (the profile's "together"):
- Lost Ark: consecutive parts split at bar lines; each part starts where the one before it ended.
- Mabinogi (PC and mobile), where an ensemble starts every scroll at once: scores that all start at bar 1. Each line (melody, chord
  1, chord 2) is filled up to its own limit; what does not fit goes on to another line or to a new score, after rests up to its
  first note (_together). Such a line is written by _Draft, which picks the default length (l) run by run, a dot on the default
  length, and b# / c- where that saves an octave change. When the characters need fewer scores than the chords have voices, the
  voices are merged (long notes end early, a chord's lowest notes are left out) and the result says how many.

MML: t tempo, l default length, v volume 0-15, o octave, < > octave down/up, c d e f g a b with # (or +) for sharp and - for flat,
r rest, & tie, a length n = a 1/n note (4/n beats), "." dotted, nN an absolute pitch (o4c = n48 = middle C, MIDI 60). Drums are
written as n codes, the only form both games accept for them (Lost Ark's drum part ignores note letters); Mabinogi's drum can be
written as note names instead (drums="names": the same keys, fewer characters, not checked in the game).

Each game has a profile (GAMES): the note lengths it keeps, the time grid and where tempo goes. Lost Ark drops notes and rests with
non-binary lengths (3, 6, 12, 24, 48: a score entered in the game and copied back lost them), so its profile allows only
1, 2, 4, 8, 16, 32 and 64 (dotted where that stays on the grid) and quantizes every note's absolute start and end to 64ths; triplets
become the nearest 64th positions. Lost Ark plays one BPM for the whole score, so tempo goes into the first track's melody only."""
import bisect
import math
import re
from fractions import Fraction

from .notes import name as note_name

TICKS = 48                                      # per beat (quarter note); a whole note = 192
ALL_DENOMINATORS = (1, 2, 3, 4, 6, 8, 12, 16, 24, 32, 48, 64)
BINARY_DENOMINATORS = (1, 2, 4, 8, 16, 32, 64)
TEMPO_GRID = 12                                 # tempo changes land on 16ths, which every profile's grid can reach


def _length_table(denominators):
    """[(ticks, token)] for the allowed denominators and their dotted forms (when the dotted value is a whole tick count)."""
    table = [(192 // n, str(n)) for n in denominators]
    table += [(192 // n * 3 // 2, f"{n}.") for n in denominators if (192 // n) % 2 == 0 and (192 // n * 3 // 2) % 3 == 0]
    return sorted(table, reverse=True)


LENGTHS = _length_table(ALL_DENOMINATORS)
NAMES = ("c", "c#", "d", "d#", "e", "f", "f#", "g", "g#", "a", "a#", "b")

# Drum kit positions (white keys F to F, 15 sounds). Lost Ark's drum part plays them two octaves above Mabinogi's drum.
DRUM_SOUNDS = ("kick", "lowTom", "snare", "rimshot", "sidestick", "ghostSnare", "lowMidTom", "highTom", "openHat", "closedHat",
               "pedalHat", "crash", "crashChoke", "ride", "rideBell")
_WHITE = (0, 2, 4, 5, 7, 9, 11, 12, 14, 16, 17, 19, 21, 23, 24)            # F F#… as offsets: F G A B C D E F G A B C D E F
DRUM_N = {"mabinogi": {s: 29 + _WHITE[i] for i, s in enumerate(DRUM_SOUNDS)},
          "lostark": {s: 53 + _WHITE[i] for i, s in enumerate(DRUM_SOUNDS)}}
# General MIDI drum keys → kit sounds (sounds the kits do not have take the closest one).
GM_DRUMS = {35: "kick", 36: "kick", 37: "sidestick", 38: "snare", 39: "rimshot", 40: "snare", 41: "lowTom", 43: "lowTom", 45: "lowTom",
            47: "lowMidTom", 48: "lowMidTom", 50: "highTom", 42: "closedHat", 44: "pedalHat", 46: "openHat", 49: "crash", 52: "crash",
            55: "crashChoke", 57: "crash", 51: "ride", 59: "ride", 53: "rideBell", 54: "closedHat", 56: "rideBell", 69: "closedHat",
            70: "closedHat", 81: "rideBell", 75: "sidestick", 76: "sidestick", 77: "sidestick"}

GAMES = {
    # parts: character limits (melody, chord 1, chord 2) or total: one limit for all three; notes: note limit per score (counted
    # conservatively: every tied piece and every t/v command); denominators: note lengths the game keeps; triplets: whether a track may
    # use the 48th grid; tempo: "every" voice or only the "first" track's melody (one BPM for the whole score); sharp: how sharps are
    # written (the game's own form); together: every score starts at bar 1 (an ensemble starts all scrolls at once), so a track
    # over the limits continues on other lines and scores after rests instead of in consecutive parts.
    "mabinogi": {"title": "Mabinogi", "parts": (1200, 800, 500), "total": None, "notes": None, "denominators": ALL_DENOMINATORS,
                 "triplets": True, "tempo": "every", "sharp": "#", "together": True,
                 "about": "one scroll per player (composition rank 1: melody 1200, chord 1 800, chord 2 500 characters); everyone starts "
                          "together in an ensemble"},
    "mabinogi-mobile": {"title": "Mabinogi Mobile", "parts": (2400, 2400, 2400), "total": None, "notes": None,
                        "denominators": ALL_DENOMINATORS, "triplets": True, "tempo": "every", "sharp": "#", "together": True,
                        "about": "one score per player, 2400 characters per part; everyone starts together in an ensemble"},
    "lostark": {"title": "Lost Ark", "parts": None, "total": 5000, "notes": 1000, "denominators": BINARY_DENOMINATORS,
                "triplets": False, "tempo": "first", "sharp": "+", "together": False,
                "about": "one track each (4 tracks, up to 10 with crystals); per track 5000 characters (melody + chord 1 + chord 2) and "
                         "1000 notes; at most 10 minutes; one BPM for the whole score (written in track 1's melody); note lengths "
                         "1-64 in powers of two only, so triplets are placed on the nearest 64th"},
}
INSTRUMENTS = {
    "mabinogi": [(("drum",), "drum"), (("piano", "keys", "epiano", "organ"), "piano"), (("harp", "pluck"), "harp"),
                 (("violin", "strings", "viola"), "violin"), (("cello", "contrabass", "bass"), "cello"), (("tuba", "trombone", "horn", "brass"), "tuba"),
                 (("flute", "piccolo", "recorder", "whistle"), "flute"), (("clarinet", "oboe", "bassoon", "sax"), "chalumeau"),
                 (("guitar", "lead", "saw", "square"), "electric guitar"), (("bell", "celesta", "glockenspiel", "xylophone", "marimba"), "xylophone"),
                 (("pad", "synth"), "lute")],
    "lostark": [(("drum",), "드럼"), (("piano", "keys", "epiano", "organ"), "피아노"), (("harp", "pluck"), "하프"),
                (("violin", "strings", "viola"), "바이올린"), (("cello", "contrabass"), "첼로"), (("tuba", "trombone", "bass"), "튜바"),
                (("horn", "brass", "trumpet"), "뿔피리"), (("flute", "piccolo", "recorder"), "플루트"), (("clarinet", "oboe", "bassoon", "sax"), "클라리넷"),
                (("lead", "saw", "square", "guitar"), "일렉트로닉 기타"), (("pad", "synth", "bell"), "어쿠스틱 기타")],
}


# Game instrument ranges as MIDI keys (C4 = 60 = o4c). Lost Ark greys out the notes outside an instrument's range and does not play
# them (official guide), but publishes no table: each bound says where it comes from, "seen" (greyed out in the game, from a screenshot)
# or "reported" (players' notes, unverified; where "O4" may mean up to C4 or B4 the lower reading is used). Instruments missing here
# are not checked, and the result says so instead of passing them.
RANGES = {
    "lostark": {"튜바": ((38, "seen"), (60, "reported")),          # D2-C4 ("O2 레~O4"); a score's C2 and C#2 were greyed out
                "첼로": ((36, "reported"), (82, "reported")),      # o2c-o5a+
                "피아노": ((36, "reported"), (96, "reported")),    # "O2~O7"
                "플루트": ((59, "reported"), (101, "reported")),   # o3b-o7f
                "하프": ((21, "reported"), (108, "reported"))},    # o0a-o8c
}
# Instruments to suggest instead when a track does not fit the first choice's range, in order.
ALTERNATIVES = {"lostark": {"튜바": ("첼로", "피아노", "하프"), "첼로": ("튜바", "피아노", "하프"), "플루트": ("피아노", "하프"),
                            "피아노": ("하프",)}}
RANGE_POLICIES = ("warn", "octave")
HOW = {"seen": "seen greyed out in the game", "reported": "players' report, unverified"}

# Mabinogi (PC) character limits per line (melody, chord 1, chord 2) at composition rank 1: with the song part, and with the song
# part left out of the score ("song-off": the limits the composing window shows then). Other ranks: give the three numbers.
LIMITS = {"rank1": (1200, 800, 500), "song-off": (1600, 1200, 900)}
DRUM_FORMS = ("n", "names")                     # Mabinogi drums as n codes, or as note names (the same keys; not checked in the game)
VOICE_POLICIES = ("fit", "all")                 # merge chord voices when the characters need fewer scores than the voices, or never
# Drum voices of a score that starts with everyone else, by part of the kit (drums and toms / hats and ride / crashes).
KIT_LINES = (("kick", "lowTom", "snare", "rimshot", "sidestick", "ghostSnare", "lowMidTom", "highTom"),
             ("openHat", "closedHat", "pedalHat", "ride", "rideBell"), ("crash", "crashChoke"))
HIT_TICKS = 24                                  # a drum hit sounds for an 8th where the next hit leaves room …
LONG_HITS = {"crash": 96}                       # … and a crash for a half note


class MmlError(ValueError):
    pass


def playable(game, instrument):
    """((lowest key, how known), (highest key, how known)) of a game instrument, or None when its range is not known here."""
    return RANGES.get(game, {}).get(instrument)


def _outside(keys, bounds):
    return [k for k in keys if not bounds[0][0] <= k <= bounds[1][0]]


def suggest_instrument(game, track, keys=None):
    """The game instrument for a track, from its sample instrument and tags; given the track's keys, one whose known range holds them
    (the first choice's alternatives are tried when notes fall outside it)."""
    words = " ".join([track["instrument"].lower()] + [t.lower() for t in track.get("tags", [])] + ["drum" if track["drums"] else ""])
    first = next((name for keys_, name in INSTRUMENTS["lostark" if game == "lostark" else "mabinogi"] if any(k in words for k in keys_)),
                 "piano" if game != "lostark" else "피아노")
    if not keys or track["drums"] or not playable(game, first) or not _outside(keys, playable(game, first)):
        return first
    best, fewest = first, len(_outside(keys, playable(game, first)))
    for other in ALTERNATIVES.get(game, {}).get(first, ()):
        count = len(_outside(keys, playable(game, other)))
        if count < fewest:
            best, fewest = other, count
    return best


def _tick(beat):
    return int(round(beat * TICKS))


def _grid(notes, triplets=True):
    """3 ticks (a 64th) or, where the game keeps triplet lengths, 4 ticks (a 48th) when that fits the track's note times better."""
    def error(step):
        return sum(abs(x * TICKS / step - round(x * TICKS / step)) for b, d, _, _ in notes for x in (b, b + d))
    return 4 if triplets and notes and error(4) < error(3) * .5 else 3


def _tempo_points(bpm, changes):
    """[(tick, bpm)]: the song's tempo map with ramps as one step per beat."""
    points, current = [(0, bpm)], bpm
    for c in sorted(changes, key=lambda c: c["Beat"]):
        ramp = c.get("RampBeats", 0) or 0
        steps = max(1, int(math.ceil(ramp))) if ramp > 0 else 0
        for i in range(steps):
            points.append((_tick(c["Beat"] + ramp * i / steps), current + (c["Bpm"] - current) * (i + .5) / steps))
        points.append((_tick(c["Beat"] + ramp), c["Bpm"]))
        current = c["Bpm"]
    merged = {}
    for tick, value in points:
        merged[int(round(tick / TEMPO_GRID)) * TEMPO_GRID] = int(round(min(255, max(32, value))))
    out = []
    for tick in sorted(merged):
        if not out or out[-1][1] != merged[tick]:
            out.append((tick, merged[tick]))
    return out


def voices(notes, grid, drums=False):
    """Single-note voices from a track's notes (quantized to the grid in ticks): top notes first, a note that overlaps the next one in
    its voice is shortened, and a short gap before the next note is closed (a release gap costs characters and is not heard in the
    game; drum hits last until the next hit). Returns [[(start, end, key, velocity)]] sorted by start."""
    return _layer(notes, grid, drums)[0]


def _layer(notes, grid, drums=False, limit=None):
    """(voices, notes cut short, notes left out): the voices of `voices`. limit: at most this many voices; a note that finds none
    free takes the voice of the note held longest, which ends there (cut short), and when every voice starts a note at that moment
    the note, the lowest of its chord, is left out."""
    events = []
    for beat, duration, key, velocity in notes:
        start = int(round(beat * TICKS / grid)) * grid
        end = max(start + grid, int(round((beat + duration) * TICKS / grid)) * grid)
        events.append((start, end, key, velocity))
    events.sort(key=lambda e: (e[0], -e[2]))
    out, shortened, dropped = [], 0, 0
    for start, end, key, velocity in events:
        for voice in out:
            last = voice[-1]
            if last[0] == start:
                continue                                            # this voice already has a note starting here (a chord tone)
            if last[1] <= start:
                voice.append((start, end, key, velocity))
                break
            if last[1] - start <= (last[1] - last[0]) // 4:          # a small legato overlap: shorten the earlier note
                voice[-1] = (last[0], start, last[2], last[3])
                voice.append((start, end, key, velocity))
                break
        else:
            if limit is None or len(out) < limit:
                out.append([(start, end, key, velocity)])
                continue
            held = [voice for voice in out if voice[-1][0] < start]
            if held:
                voice = min(held, key=lambda voice: voice[-1][0])
                voice[-1] = (voice[-1][0], start, voice[-1][2], voice[-1][3])
                voice.append((start, end, key, velocity))
                shortened += 1
            else:
                dropped += 1
    for voice in out:
        for i in range(len(voice) - 1):
            start, end, key, velocity = voice[i]
            gap = voice[i + 1][0] - end
            if 0 < gap and (drums and voice[i + 1][0] - start <= 192 or gap <= max(grid, (end - start) // 8)):
                voice[i] = (start, voice[i + 1][0], key, velocity)
    return out, shortened, dropped


def _kit_voices(notes, grid, end, codes):
    """Drum voices for a score that starts with everyone else, by part of the kit (KIT_LINES): each line then keeps a steady rhythm,
    which takes fewer length changes, and stays near one octave when written as note names. A hit whose line already plays at that
    moment goes to another line, two hits on the same sound at once are one hit, and a hit lasts until the next one on its line (up
    to a whole note; else HIT_TICKS / LONG_HITS, up to `end`). Returns [[(start, end, n code, velocity)]]."""
    row_of = {codes[sound]: row for row, sounds in enumerate(KIT_LINES) for sound in sounds}
    long_hits = {codes[sound]: ticks for sound, ticks in LONG_HITS.items()}
    hits = {}
    for beat, _, key, velocity in notes:
        at = (int(round(beat * TICKS / grid)) * grid, key)
        hits[at] = max(velocity, hits.get(at, 0))
    rows, last = [[] for _ in KIT_LINES], [None] * len(KIT_LINES)
    for (start, key), velocity in sorted(hits.items(), key=lambda hit: (hit[0][0], row_of.get(hit[0][1], 0), hit[0][1])):
        row = row_of.get(key, 0)
        for index in [row] + [r for r in reversed(range(len(KIT_LINES))) if r != row] + list(range(len(KIT_LINES), len(rows))):
            if last[index] != start:
                break
        else:
            index = len(rows)
            rows.append([])
            last.append(None)
        rows[index].append((start, key, velocity))
        last[index] = start
    out = []
    for row in rows:
        voice = []
        for i, (start, key, velocity) in enumerate(row):
            following = row[i + 1][0] if i + 1 < len(row) else None
            if following is not None and following - start <= 192:
                stop = following
            else:
                stop = min(start + long_hits.get(key, HIT_TICKS), following if following is not None else max(end, start + grid))
            voice.append((start, stop, key, velocity))
        if voice:
            out.append(voice)
    return out


_TABLES = {}
_BEST = {}


def _lengths(ticks, denominators=ALL_DENOMINATORS):
    """Length tokens adding up to `ticks` using only the allowed denominators, as few characters as possible (whole notes first for
    long values). Each set of denominators has its own table and cache, so games never share a length policy."""
    key = tuple(denominators)
    if key not in _TABLES:
        _TABLES[key] = _length_table(key)
        _BEST[key] = {0: []}
    table, best_of = _TABLES[key], _BEST[key]
    head = []
    while ticks > 384:
        head.append("1")
        ticks -= 192
    if ticks not in best_of:
        for t in range(1, ticks + 1):                           # shortest decomposition, built up once and cached
            if t in best_of:
                continue
            best = None
            for value, token in table:
                if value <= t and best_of.get(t - value) is not None:
                    candidate = [token] + best_of[t - value]
                    if best is None or (len(candidate), sum(map(len, candidate))) < (len(best), sum(map(len, best))):
                        best = candidate
            best_of[t] = best
    if best_of[ticks] is None:
        raise MmlError(f"cannot write {ticks} ticks with lengths {', '.join(map(str, key))}")
    order = dict((tok, v) for v, tok in table)
    return head + sorted(best_of[ticks], key=lambda token: -order[token])


DYNAMICS = ("coarse", "full", "none")


class _Writer:
    def __init__(self, drums, drum_map, dynamics="coarse", fixed=None, denominators=ALL_DENOMINATORS, sharp="#"):
        self.drums, self.drum_map, self.dynamics, self.fixed = drums, drum_map, dynamics, fixed
        self.denominators, self.sharp = denominators, sharp
        self.text, self.octave, self.length, self.volume, self.notes = [], 4, "4", 8, 0

    def lengths(self, ticks):
        return _lengths(ticks, self.denominators)

    def emit(self, token):
        self.text.append(token)

    def tempo(self, bpm):
        self.emit(f"t{bpm}")

    def set_volume(self, velocity):
        """full: every change; coarse: levels 3 apart, written only when they change (saves characters); none: one level per part."""
        if self.dynamics == "none" or (self.dynamics == "coarse" and self.drums):     # drum accents would cost a v on every hit
            v = self.fixed
        else:
            v = max(1, min(15, int(round(velocity * 15))))
            if self.dynamics == "coarse":
                v = min(15, max(3, int(round(v / 3)) * 3))
        if v != self.volume:
            self.emit(f"v{v}")
            self.volume = v

    def rest(self, ticks):
        for token in self.lengths(ticks):
            self.emit("r" if token == self.length else "r" + token)

    def note(self, ticks, key, velocity, tied=False):
        """A note (tied = the continuation of the previous one, after a tempo change: counted once, written with '&')."""
        self.set_volume(velocity)
        if not tied:
            self.notes += 1
        tokens = self.lengths(ticks)
        if self.drums:                                      # a drum hit is never tied: the first length plays, the rest is silence
            if tokens[0] != self.length:
                self.emit(f"l{tokens[0]}")
                self.length = tokens[0]
            self.emit(f"n{key}")
            for token in tokens[1:]:
                self.emit("r" if token == self.length else "r" + token)
            return
        octave, name = key // 12 - 1, NAMES[key % 12].replace("#", self.sharp)
        prefix = ""
        if octave != self.octave:
            diff = octave - self.octave
            prefix = ">" * diff if 0 < diff <= 1 else "<" * -diff if -1 <= diff < 0 else f"o{octave}"
        pieces = [("&" if tied else "") + prefix + name + ("" if tokens[0] == self.length else tokens[0])]
        for token in tokens[1:]:
            pieces.append("&" + name + ("" if token == self.length else token))
        self.octave = octave
        self.emit("".join(pieces))

    def result(self):
        return "".join(self.text)


def _default_length(voice_events, denominators=ALL_DENOMINATORS):
    """The note length used most often (fewest characters when set with l)."""
    counts = {}
    for start, end, _, _ in voice_events:
        for token in _lengths(end - start, denominators):
            counts[token] = counts.get(token, 0) + 1
    return max(counts, key=lambda t: (counts[t] * len(t), -len(t))) if counts else "4"


def write_voice(events, start, end, tempo, drums=False, drum_map=None, dynamics="coarse", denominators=ALL_DENOMINATORS, sharp="#",
                with_tempo=True, carry=False):
    """MML for one voice between ticks [start, end): tempo changes (unless with_tempo is False: the game has one BPM, written in
    another voice), default length, volume, notes and rests. Notes crossing the boundaries are cut there. carry: this voice holds the
    tempo for every track, so changes after its last note are written too (rests up to each)."""
    inside = [(max(s, start), min(e, end), k, v) for s, e, k, v in events if e > start and s < end]
    level = max(1, min(15, int(round(sum(v for _, _, _, v in inside) / len(inside) * 15)))) if inside else 8
    w = _Writer(drums, drum_map, dynamics, level, denominators, sharp)
    w.length = _default_length(inside, denominators)
    if with_tempo:
        w.tempo([bpm for tick, bpm in tempo if tick <= start][-1])
    if w.length != "4":
        w.emit(f"l{w.length}")
    changes = [(tick, bpm) for tick, bpm in tempo if start < tick < end] if with_tempo else []
    cursor = start

    def advance(to):
        nonlocal cursor
        while changes and changes[0][0] <= to:
            tick, bpm = changes.pop(0)
            if tick > cursor:
                w.rest(tick - cursor)
                cursor = tick
            w.tempo(bpm)
        if to > cursor:
            w.rest(to - cursor)
            cursor = to

    for s, e, key, velocity in inside:
        advance(s)
        if drums and changes and changes[0][0] < e:
            e = changes[0][0]                               # a drum hit ends at a tempo change instead of being tied across it
        # A tempo change inside the note: the note is split there and tied across the change ("c4t100&c8"), so the change lands on time.
        tied = False
        while changes and changes[0][0] < e:
            tick, bpm = changes.pop(0)
            w.note(tick - cursor, key, velocity, tied)
            w.tempo(bpm)
            cursor, tied = tick, True
        w.note(e - cursor, key, velocity, tied)
        cursor = e
    if carry and changes:
        advance(changes[-1][0])
    return w.result(), w.notes


_FAR = 10 ** 9


class _Lengths:
    """A profile's note lengths for _Draft: one token per duration (its shortest spelling), the default lengths (l) a line can be
    in, and what each token costs under each of them."""
    _made = {}

    @classmethod
    def of(cls, denominators):
        key = tuple(denominators)
        if key not in cls._made:
            cls._made[key] = cls(key)
        return cls._made[key]

    def __init__(self, denominators):
        shortest = {}
        for ticks, token in _length_table(denominators):
            if ticks not in shortest or (len(token), token) < (len(shortest[ticks]), shortest[ticks]):
                shortest[ticks] = token
        self.tokens = sorted(shortest.items(), reverse=True)         # [(ticks, token)], longest first
        self.states = [token for _, token in self.tokens]
        self.start = self.states.index("4")                          # the game's default before any l
        self.switch = [len(token) + 1 for token in self.states]
        # After a note or rest: nothing when the length is the default, a dot when it is the default dotted ("l8" then "c."), its
        # own digits otherwise. Under a dotted default only that length is written: no digits after "l4.".
        self.suffix = {token: ["" if token == state else None if state.endswith(".") else "." if token == state + "." else token
                               for state in self.states] for token in self.states}
        self.fewest, self._splits, self._hits, self._tables = [0], {}, {}, {}

    def splits(self, ticks):
        """Every way to write `ticks` with the fewest tokens (at most six ways), longest token first; [] when it cannot be written."""
        if ticks not in self._splits:
            longest, token = self.tokens[0]
            head, left = [], ticks
            while left > longest * 8:                                # a long rest or held note: runs of the longest token first
                head.append(token)
                left -= longest
            while len(self.fewest) <= left:
                at = len(self.fewest)
                counts = [self.fewest[at - value] for value, _ in self.tokens if value <= at and self.fewest[at - value] is not None]
                self.fewest.append(min(counts) + 1 if counts else None)
            found = []

            def walk(left, first, taken):
                if left == 0:
                    found.append(tuple(taken))
                for index in range(first, len(self.tokens) if left else 0):
                    value, token = self.tokens[index]
                    if len(found) >= 6 or value * self.fewest[left] < left:
                        break                                       # tokens from here on are too short to fill `left` in that many
                    if value <= left and self.fewest[left - value] == self.fewest[left] - 1:
                        walk(left - value, index, taken + [token])

            if left > 0 and self.fewest[left] is not None:
                walk(left, 0, head)
            self._splits[ticks] = found
        return self._splits[ticks]

    def written(self, ticks):
        splits = self.splits(ticks)
        if not splits:
            raise MmlError(f"cannot write {ticks} ticks with lengths {', '.join(self.states)}")
        return splits

    def rests(self, ticks):
        """The splits of a rest, piece by piece: a run of the longest token on its own (so it can take that length as the default:
        "l1.rrr"), then what is left."""
        longest, token = self.tokens[0]
        run, left = divmod(ticks, longest)
        if run < 2 or left and not self.splits(left):
            return [self.written(ticks)]
        return [[(token,) * run]] + ([self.splits(left)] if left else [])

    def hits(self, span, floor):
        """[(hit token, rest tokens)] for a drum hit with `span` ticks to itself: it sounds for a token of at least `floor` ticks
        (or the longest one the span holds) and the rest of the span is silence; longest hit first. At least one of them fills the
        span or is undotted: an n code plays the default length, and after a dotted one no other rest can be written."""
        if (span, floor) not in self._hits:
            low = max((value for value, token in self.tokens if value <= min(span, floor) and
                       (value == span or not token.endswith(".") and self.splits(span - value))), default=_FAR)
            self._hits[(span, floor)] = [(token, self.splits(span - value)[0] if span > value else ())
                                         for value, token in self.tokens if low <= value <= span and (span == value or self.splits(span - value))]
        if not self._hits[(span, floor)]:
            raise MmlError(f"cannot write a drum hit of {span} ticks with lengths {', '.join(self.states)}")
        return self._hits[(span, floor)]

    def table(self, choices):
        """[(characters, choice)] per default length for one note, rest or hit. choices: ((must, plain, rests), …) — plain: tokens
        written after a note name, rests: tokens each written after an r, must: the token the default length has to be (an n code
        has no length of its own: it plays the default)."""
        if choices not in self._tables:
            rows = []
            for index, state in enumerate(self.states):
                best = (_FAR, 0)
                for choice, (must, plain, rests) in enumerate(choices):
                    if must is not None and must != state:
                        continue
                    suffixes = [self.suffix[token][index] for token in plain + rests]
                    if None in suffixes:
                        continue
                    cost = sum(map(len, suffixes)) + len(rests)
                    if cost < best[0]:
                        best = (cost, choice)
                rows.append(best)
            self._tables[choices] = rows
        return self._tables[choices]


class _Draft:
    """One line (melody, chord 1 or chord 2) of a score that starts at bar 1, written from tick 0: rests up to each note, tempo
    changes on their ticks (a note is tied across one, a drum hit ends there), and the default length, octaves and note names that
    make the text shortest. events: [(start, end, key, volume level)], in order and not overlapping. chars[k] is the length of the
    text for the first k + 1 events (the shortest for that many, so a line can be filled right up to its limit); text(k) writes it.
    letters: drums as note names instead of n codes; floors: {n code: ticks} a hit sounds for where it has room (default HIT_TICKS)."""

    def __init__(self, events, tempo, lengths, drums=False, letters=False, sharp="#", floors=None):
        self.lengths, self.sharp, self.count = lengths, sharp, len(events)
        self.items, self.choices, self.pitches, self.marks = [("t", tempo[0][1])], [], [], []
        tables, fixed, cursor, volume, change = [], len(f"t{tempo[0][1]}"), 0, 8, 1

        def group(choices):
            self.choices.append(choices)
            tables.append(lengths.table(choices))
            return len(tables) - 1

        def rest(ticks):
            for splits in lengths.rests(ticks):
                self.items.append(("r", group(tuple((None, (), split) for split in splits))))

        def rest_to(tick):
            nonlocal cursor, change, fixed
            while change < len(tempo) and tempo[change][0] <= tick:
                at, bpm = tempo[change]
                change += 1
                if at > cursor:
                    rest(at - cursor)
                    cursor = at
                self.items.append(("t", bpm))
                fixed += len(f"t{bpm}")
            if tick > cursor:
                rest(tick - cursor)
                cursor = tick

        for start, end, key, level in events:
            rest_to(start)
            if level != volume:
                self.items.append(("v", level))
                fixed += len(f"v{level}")
                volume = level
            if drums:                                               # a hit and the silence after it, up to the next hit or tempo change
                end = min(end, tempo[change][0]) if change < len(tempo) else end
                hits = lengths.hits(end - start, (floors or {}).get(key, HIT_TICKS))
                if letters:
                    self.pitches.append((key + 12, 1, False))
                    self.items.append(("k", group(tuple((None, (hit,), rests) for hit, rests in hits)), len(self.pitches) - 1))
                else:
                    self.items.append(("d", group(tuple((hit, (), rests) for hit, rests in hits)), key))
                    fixed += len(f"n{key}")
            else:
                cuts = []                                           # tempo changes inside the note: split there and tied across
                while change < len(tempo) and tempo[change][0] < end:
                    cuts.append(tempo[change])
                    change += 1
                if cuts:
                    edges = [start] + [at for at, _ in cuts] + [end]
                    pieces = [lengths.written(b - a)[0] for a, b in zip(edges, edges[1:])]
                    choices = ((None, tuple(token for piece in pieces for token in piece), ()),)
                    shape = [(len(piece), bpm) for piece, (_, bpm) in zip(pieces, cuts + [(end, None)])]
                    fixed += len(cuts) + sum(len(f"t{bpm}") for _, bpm in cuts)
                else:
                    choices, shape = tuple((None, split, ()) for split in lengths.written(end - start)), None
                tokens = len(choices[0][1])
                fixed += tokens - (len(cuts) + 1)                   # the ties inside each piece
                self.pitches.append((key, tokens, True))
                self.items.append(("n", group(choices), len(self.pitches) - 1, shape))
            cursor = end
            self.marks.append((len(self.items), len(tables), len(self.pitches), fixed))
        # The default length of every note, rest and hit: the cheapest path through the lengths, switching with an l where it pays.
        states, switch = range(len(lengths.states)), lengths.switch
        cost = [_FAR] * len(lengths.states)
        cost[lengths.start] = 0
        self.back, best, self.at = [], [], []
        for table in tables:
            low = min(cost)
            origin = cost.index(low)
            new, row = [_FAR] * len(cost), [None] * len(cost)
            for state in states:
                chars, choice = table[state]
                if chars >= _FAR:
                    continue
                if cost[state] <= low + switch[state]:
                    new[state], row[state] = cost[state] + chars, (state, choice)
                else:
                    new[state], row[state] = low + switch[state] + chars, (origin, choice)
            cost = new
            self.back.append(row)
            best.append(min(cost))
            self.at.append(cost.index(best[-1]))
        # Octaves and note names the same way: c as b# an octave lower, b as c- an octave higher, where it saves octave changes.
        cost = {4: 0}
        self.names, named, self.octave = [], [], []
        for key, tokens, respell in self.pitches:
            octave = key // 12 - 1
            spellings = [(octave, NAMES[key % 12].replace("#", sharp))]
            if respell and key % 12 == 0 and octave > 1:
                spellings.append((octave - 1, "b" + sharp))
            if respell and key % 12 == 11 and octave < 8:
                spellings.append((octave + 1, "c-"))
            new, row = {}, {}
            for target, name in spellings:
                chars, origin = min((c + (0 if o == target else 1 if abs(o - target) == 1 else 2), o) for o, c in cost.items())
                new[target], row[target] = chars + len(name) * tokens, (origin, name)
            cost = new
            self.names.append(row)
            self.octave.append(min(cost, key=cost.get))
            named.append(cost[self.octave[-1]])
        self.chars = [fixed + (best[groups - 1] if groups else 0) + (named[pitches - 1] if pitches else 0)
                      for _, groups, pitches, fixed in self.marks]

    def text(self, count=None):
        """The MML of the first `count` events (all of them by default)."""
        count = self.count if count is None else count
        if not count:
            return ""
        items, groups, pitches, _ = self.marks[count - 1]
        lengths, chosen, spelled = self.lengths, [None] * groups, [None] * pitches
        state = self.at[groups - 1]
        for index in range(groups - 1, -1, -1):
            origin, choice = self.back[index][state]
            chosen[index] = (state, self.choices[index][choice])
            state = origin
        octave = self.octave[pitches - 1] if pitches else 4
        for index in range(pitches - 1, -1, -1):
            origin, name = self.names[index][octave]
            spelled[index] = (octave, name)
            octave = origin
        out, state, octave = [], lengths.start, 4
        for index, item in enumerate(self.items[:items]):
            if item[0] in "tv":
                out.append(f"{item[0]}{item[1]}")
                continue
            default, (_, plain, rests) = chosen[item[1]]
            if default != state:
                out.append("l" + lengths.states[default])
                state = default
            if item[0] == "d":
                out.append(f"n{item[2]}")
            elif item[0] != "r":
                target, name = spelled[item[2]]
                if target != octave:
                    out.append(">" if target == octave + 1 else "<" if target == octave - 1 else f"o{target}")
                    octave = target
                written = [name + lengths.suffix[token][state] for token in plain]
                if item[0] == "n" and item[3]:                      # pieces tied across tempo changes: "c4t100&c8"
                    first = 0
                    for tokens, bpm in item[3]:
                        out.append("&".join(written[first:first + tokens]) + (f"t{bpm}&" if bpm is not None else ""))
                        first += tokens
                else:
                    out.append("&".join(written))
            if index < items - 1:                                   # nothing to wait for after the line's last hit
                out.extend("r" + lengths.suffix[token][state] for token in rests)
        return "".join(out)


def _levels(voice, dynamics, drums):
    """[(start, end, key, v level)] for a voice. full: every note's own level; coarse: levels 3 apart (drum accents would cost a v
    on every hit: one level); none: one level for the voice."""
    even = max(1, min(15, int(round(sum(v for _, _, _, v in voice) / len(voice) * 15)))) if voice else 8
    out = []
    for start, end, key, velocity in voice:
        level = even
        if dynamics == "full" or (dynamics == "coarse" and not drums):
            level = max(1, min(15, int(round(velocity * 15))))
            if dynamics == "coarse":
                level = min(15, max(3, int(round(level / 3)) * 3))
        out.append((start, end, key, level))
    return out


def _together(parts, limits, draft):
    """([[line events, …] per score], characters of the voices written whole) for scores that all start at bar 1. parts: single-note
    voices [(start, end, key, level)]; limits: characters per line of one score (melody, chord 1, chord 2), largest first; draft:
    events → _Draft. When every voice fits a line of its own they keep their order, three to a score. Otherwise the longest voices
    take the largest lines, each line is filled up to its limit, and what is left over goes on, in order of time, to a line that is
    free by then (after rests up to its first note): the one that holds all of it most tightly, else the one that holds most of
    it, else a new score."""
    width = len(limits)
    whole = [draft(part).chars[-1] for part in parts]
    if max(whole) >= _FAR:
        raise MmlError("internal error: a voice has a length that cannot be written")
    if all(chars <= limits[index % width] for index, chars in enumerate(whole)):
        return [parts[index:index + width] for index in range(0, len(parts), width)], sum(whole)
    lines = []

    def open_score():
        lines.extend({"limit": limit, "score": len(lines) // width, "events": []} for limit in limits)
        return lines[-width:]

    def room(line, events):
        """(events of these the line can take after its own, characters left over then)."""
        chars = draft(line["events"] + events).chars[len(line["events"]):]
        count = bisect.bisect_right(chars, line["limit"])
        return count, line["limit"] - chars[count - 1] if count else 0

    for _ in range(max(1, -(-sum(whole) // sum(limits)))):
        open_score()
    homes = sorted(lines, key=lambda line: (-line["limit"], line["score"]))
    waiting = []
    for rank, index in enumerate(sorted(range(len(parts)), key=lambda index: -whole[index])):
        count = room(homes[rank], parts[index])[0] if rank < len(homes) else 0
        if count:
            homes[rank]["events"] = parts[index][:count]
        if count < len(parts[index]):
            waiting.append(parts[index][count:])
    while waiting:
        waiting.sort(key=lambda events: (events[0][0], -len(events)))
        events = waiting.pop(0)
        best = None
        for line in lines:
            if line["events"] and line["events"][-1][1] > events[0][0]:
                continue                                            # still playing when these notes start
            count, left = room(line, events)
            rank = (1, -left) if count == len(events) else (0, count)
            if count and (best is None or rank > best[0]):
                best = (rank, line, count)
        if best is None:
            line = open_score()[0]
            count = room(line, events)[0] or len(events)            # not even one note fits an empty line: kept, and reported
        else:
            _, line, count = best
        line["events"] = line["events"] + events[:count]
        if count < len(events):
            waiting.append(events[count:])
    scores = [[line["events"] for line in lines[first:first + width] if line["events"]] for first in range(0, len(lines), width)]
    return [score for score in scores if score], sum(whole)


def _ensemble(notes, grid, drums, rules, tempo, end, dynamics, letters, merge, drum_map):
    """([(line events, line texts) per score], voices, merged) for one track of a profile whose scores start together. voices: the
    single-note voices the scores hold; merged: None, or {"voices": [before, after], "scores": [before, after], "shortened",
    "dropped"} when the chords had more voices than the characters need scores and were merged down (merge allows it; never drums):
    the fewest scores for which at most 1% of the notes (or two) are left out. Every score is read back and checked."""
    lengths, limits = _Lengths.of(rules["denominators"]), rules["parts"]
    floors = {drum_map[sound]: ticks for sound, ticks in LONG_HITS.items()}

    def draft(events):
        return _Draft(events, tempo, lengths, drums, letters, rules["sharp"], floors)

    def layer(limit=None, stacked=False):
        if drums and not stacked:
            layered, shortened, dropped = _kit_voices(notes, grid, end, drum_map), 0, 0
        else:
            layered, shortened, dropped = _layer(notes, grid, drums, limit)
        parts = [_levels([(s, min(e, end), k, v) for s, e, k, v in voice if s < end], dynamics, drums) for voice in layered]
        return [part for part in parts if part], shortened, dropped

    parts = layer()[0]
    if not parts:
        return [], [], None
    scores, chars = _together(parts, limits, draft)
    if drums:                                   # hits stacked like a chord (highest first) now and then take fewer scores
        hits = {(int(round(beat * TICKS / grid)), key): [beat, duration, key, velocity]
                for beat, duration, key, velocity in sorted(notes, key=lambda n: n[3])}
        notes = list(hits.values())             # two hits on the same sound at once are one hit, the louder
        other = layer(stacked=True)[0]
        packed, size = _together(other, limits, draft)
        if (len(packed), size) < (len(scores), chars):
            parts, scores, chars = other, packed, size
    merged, need = None, max(1, -(-chars // int(sum(limits) * .97)))
    if merge and not drums and len(parts) > len(limits) and len(scores) > need:
        count = sum(map(len, parts))
        for target in range(need, len(scores)):
            for limit in range(len(limits) * target, len(limits) * (target - 1), -1):   # one line short of full leaves room to move on
                fewer, shortened, dropped = layer(limit)
                if dropped > max(2, count // 100):
                    break
                packed = _together(fewer, limits, draft)[0]
                if len(packed) <= target:
                    merged = {"voices": [len(parts), len(fewer)], "scores": [len(scores), len(packed)], "shortened": shortened,
                              "dropped": dropped}
                    parts, scores = fewer, packed
                    break
            if merged:
                break
    if sorted(e for rows in scores for row in rows for e in row) != sorted(e for part in parts for e in part):
        raise MmlError("internal error: the scores do not hold the track's notes")
    out = []
    for rows in scores:
        texts = [draft(row).text() for row in rows]
        _check(texts, rows, 0, end, drums, rules, letters)
        out.append((rows, texts))
    return out, parts, merged


def _limits(game, limits):
    """(melody, chord 1, chord 2) character limits for a Mabinogi profile and how to name them: a LIMITS name (Mabinogi PC) or three
    numbers, largest first ("1200,800,500"; lower composition ranks have lower limits). None when the name is not for this game."""
    if limits in LIMITS:
        if game != "mabinogi":
            return None
        return LIMITS[limits], {"rank1": "composition rank 1", "song-off": "composition rank 1 with the song part left out"}[limits]
    try:
        numbers = tuple(int(x) for x in (limits.split(",") if isinstance(limits, str) else limits))
    except (TypeError, ValueError):
        numbers = ()
    if len(numbers) != 3 or min(numbers) < 1 or list(numbers) != sorted(numbers, reverse=True):
        raise MmlError(f"MML limits must be one of {', '.join(LIMITS)} or three numbers, largest first (melody,chord1,chord2), "
                       f"not '{limits}'")
    return numbers, "limits given"


def _pitched_key(key, warnings, where):
    """MIDI key inside o1c-o8c (n12-n96), moved by octaves when outside."""
    moved = key
    while moved < 24:
        moved += 12
    while moved > 108:
        moved -= 12
    if moved != key:
        warnings.add(f"{where}: notes outside o1c-o8c were moved by octaves")
    return moved


def _bpm_at(tempo, tick):
    return [bpm for t, bpm in tempo if t <= tick][-1]


def score(meta, game, dynamics="coarse", instruments=None, range_policy="warn", limits=None, drum_form="n", voice_policy="fit"):
    """{"game", "title", "about", "together", "scores": [{"track", "source", "drums", "part", "of", "instrument", "mml", "chars": [...],
    "notes", "nodes", "bars": [first, last], "start", "end", "fits", "range"}], "quantized": {...}, "repairs": [...], "merged": [...],
    "warnings": [...]} for compiled spec metadata. Every score is read back with the game's profile before it is returned: MmlError
    if it holds anything the game would not keep. instruments: {track: game instrument} instead of the suggestions. range_policy:
    "warn" keeps notes outside the instrument's known range and reports them (the game does not play them); "octave" moves them by
    octaves into the range and lists each move in "repairs" (from the spec's own notes, so exporting again never moves a note twice).

    together (Mabinogi): every score starts at bar 1 ("start" is 0; "bars" are the bars its notes are in, "part" / "of" count the
    track's scores, which play at the same time). Otherwise (Lost Ark) a track's parts follow one another from "start". The rest is
    for Mabinogi and leaves Lost Ark as it is: limits, a LIMITS name or three numbers (characters per line); drum_form "names"
    writes drums as note names instead of n codes; voice_policy "fit" merges a track's chord voices when its characters need fewer
    scores than its voices do (listed in "merged" and the warnings), "all" keeps every note."""
    if game not in GAMES:
        raise MmlError(f"MML game must be one of {', '.join(GAMES)}")
    if dynamics not in DYNAMICS:
        raise MmlError(f"MML dynamics must be one of {', '.join(DYNAMICS)}")
    if range_policy not in RANGE_POLICIES:
        raise MmlError(f"MML range policy must be one of {', '.join(RANGE_POLICIES)}")
    if drum_form not in DRUM_FORMS:
        raise MmlError(f"MML drums must be one of {', '.join(DRUM_FORMS)}")
    if voice_policy not in VOICE_POLICIES:
        raise MmlError(f"MML voices must be one of {', '.join(VOICE_POLICIES)}")
    unknown = set(instruments or {}) - {t["name"] for t in meta["tracks"]}
    if unknown:
        raise MmlError(f"--instrument names unknown tracks {sorted(unknown)} (tracks: {', '.join(t['name'] for t in meta['tracks'])})")
    rules, notices, merges = dict(GAMES[game]), [], []
    chosen = _limits(game, limits) if limits and rules["together"] else None
    if chosen:
        rules["parts"] = chosen[0]
        rules["about"] = (f"one {'scroll' if game == 'mabinogi' else 'score'} per player ({chosen[1]}: melody {chosen[0][0]}, chord 1 "
                          f"{chosen[0][1]}, chord 2 {chosen[0][2]} characters); everyone starts together in an ensemble")
    elif limits:
        notices.append(f"limits '{limits}' do not apply to {rules['title']}, which keeps its own")
    if drum_form != "n" and not rules["together"]:
        notices.append(f"drums as note names are for Mabinogi: {rules['title']}'s drum part reads n codes only")
    letters = drum_form == "names" and rules["together"]
    tempo = _tempo_points(meta["bpm"], meta["tempo"])
    step = 1 if rules["triplets"] else 3                      # bar lines and the end on the profile's smallest note
    bars = [int(round(_tick(b) / step)) * step
            for b in (meta.get("barStarts") or [i * meta["meter"] for i in range(int(meta["loop"] // meta["meter"]) + 1)])]
    bars = sorted(set(bars))
    end = int(round(_tick(meta["loop"]) / step)) * step
    if not bars or bars[-1] < end:
        bars.append(end)
    warnings, scores, repairs = set(notices), [], []
    moved, total, worst = 0, 0, (0.0, 0.0)                    # notes the grid moved; the largest move (beats, ms)
    drum_map = DRUM_N["lostark" if game == "lostark" else "mabinogi"]
    tempo_written = False
    for t in meta["tracks"]:
        if t.get("mute") or not t["notes"]:
            continue
        notes = []
        for beat, duration, key, velocity in t["notes"]:
            if t["drums"]:
                sound = GM_DRUMS.get(key)
                if sound is None:
                    warnings.add(f"track '{t['name']}': drum key {key} has no kit sound in the game and was left out")
                    continue
                if sound == "snare" and velocity < .4:
                    sound = "ghostSnare"
                notes.append([beat, min(duration, .25), drum_map[sound], velocity])
            else:
                notes.append([beat, duration, _pitched_key(key, warnings, f"track '{t['name']}'"), velocity])
        instrument, bounds = _instrument(game, t, notes, instruments, warnings)
        if bounds and range_policy == "octave":
            lo, hi = bounds[0][0], bounds[1][0]
            for n in notes:
                key = n[2]
                while key < lo and key + 12 <= hi:
                    key += 12
                while key > hi and key - 12 >= lo:
                    key -= 12
                if key != n[2]:
                    repairs.append({"track": t["name"], "beat": round(n[0], 6), "from": n[2], "to": key, "delta": key - n[2],
                                    "reason": f"outside {instrument} {note_name(lo)}-{note_name(hi)}"})
                    n[2] = key
        grid = 3 if t["drums"] else _grid(notes, rules["triplets"])
        for beat, duration, _, _ in notes:
            total += 1
            shift = max(abs(int(round(x * TICKS / grid)) * grid - x * TICKS) / TICKS
                        for x in ((beat,) if t["drums"] else (beat, beat + duration)))
            if shift > 1e-6:
                moved += 1
                worst = max(worst, (shift, shift * 60000 / _bpm_at(tempo, _tick(beat))))
        if rules["together"]:
            sheets, layered, merged = _ensemble(notes, grid, t["drums"], rules, tempo, end, dynamics, letters, voice_policy == "fit",
                                                drum_map)
            for rows, texts in sheets:
                nodes, starts = sum(_nodes(text) for text in texts), [e[0] for row in rows for e in row]
                scores.append({"mml": "MML@" + ",".join(texts) + ";", "chars": [len(text) for text in texts],
                               "notes": sum(map(len, rows)), "nodes": nodes,
                               "bars": [bisect.bisect_right(bars, min(starts)), bisect.bisect_right(bars, max(starts))],
                               "start": 0.0, "end": max(e[1] for row in rows for e in row) / TICKS, "fits": _fits(texts, nodes, rules),
                               "track": t["name"], "source": t["name"], "drums": t["drums"], "instrument": instrument,
                               "range": _range_row(game, instrument, [e[2] for row in rows for e in row], bounds, t["drums"])})
            if merged:
                merges.append(dict(merged, track=t["name"]))
                warnings.add(f"track '{t['name']}': its chords have up to {merged['voices'][0]} notes ({merged['scores'][0]} scores) but "
                             f"its characters fit {merged['scores'][1]}, so it is written in {merged['voices'][1]} voices: "
                             f"{merged['shortened']} long notes end early, where a new note takes their voice, and {merged['dropped']} "
                             f"notes, the lowest of their chords, are left out ('--voices all' keeps every note in "
                             f"{merged['scores'][0]} scores)")
            if len(sheets) > 1:
                warnings.add(f"track '{t['name']}': {len(sheets)} scores, one player each ({len(layered)} voices, "
                             f"{sum(len(text) for _, texts in sheets for text in texts)} characters); all of them start at bar 1, and "
                             "the ones whose notes come later begin with rests" +
                             ("; drums as note names ('--drums names') take fewer characters, not checked in the game"
                              if t["drums"] and not letters else ""))
        else:
            layered = voices(notes, grid, t["drums"])
        if not layered:
            continue
        groups = [layered[i:i + 3] for i in range(0, len(layered), 3)] if not rules["together"] else []
        if len(groups) > 1:
            warnings.add(f"track '{t['name']}': chords of {len(layered)} notes need {len(groups)} scores (three voices each)")
        for g, group in enumerate(groups):
            # "first": one BPM for the whole score, written in the first track's melody (which then carries every change)
            carry = 0 if rules["tempo"] == "first" and not tempo_written and g == 0 else None
            for segment in _segments(group, bars, end, tempo, t["drums"], drum_map, rules, dynamics, carry):
                label = t["name"] if len(groups) == 1 else f"{t['name']} {g + 1}"
                a, b = _tick(segment["start"]), _tick(segment["end"])
                keys = [e[2] for voice in group for e in voice if a <= e[0] < b]
                scores.append(dict(segment, track=label, source=t["name"], drums=t["drums"], instrument=instrument,
                                   range=_range_row(game, instrument, keys, bounds, t["drums"])))
        if bounds:                                                # the final events, after every octave move and the grid
            out = sorted((e[0], e[2]) for voice in layered for e in voice if not bounds[0][0] <= e[2] <= bounds[1][0])
            if out:
                below = sum(1 for _, k in out if k < bounds[0][0])
                where = sorted({bisect.bisect_right(bars, tick) for tick, _ in out})
                detail = ", ".join(x for x in (
                    f"{below} below {note_name(bounds[0][0])} ({HOW[bounds[0][1]]})" if below else "",
                    f"{len(out) - below} above {note_name(bounds[1][0])} ({HOW[bounds[1][1]]})" if len(out) > below else "") if x)
                warnings.add(f"track '{t['name']}': {len(out)} of {sum(len(v) for v in layered)} notes are outside {instrument}'s range "
                             f"({detail}), in bars {', '.join(map(str, where[:12]))}{'…' if len(where) > 12 else ''}: the game greys them "
                             f"out and does not play them; move the part by octaves, choose another instrument "
                             f"(--instrument \"{t['name']}=…\") or export with --range octave")
        tempo_written = True
    parts_of = {}
    for s in scores:
        parts_of.setdefault(s["track"], []).append(s)
    for label, items in parts_of.items():
        for i, s in enumerate(items):
            s["part"], s["of"] = i + 1, len(items)
    if moved:
        why = ("Lost Ark keeps only binary note lengths, so triplets and other odd positions moved to the nearest 64th; "
               if not rules["triplets"] else "")
        warnings.add(f"{moved} of {total} notes moved to the MML time grid (at most {worst[0]:.4g} beat, {worst[1]:.1f} ms): {why}the WAV "
                     "plays the original timing; 'mml --compare' writes a spec that plays the MML as the game reads it")
    if game == "lostark":
        if len(parts_of) > 10:
            warnings.add(f"{len(parts_of)} tracks: Lost Ark has at most 10; merge or drop tracks")
        seconds = _seconds(meta)
        if seconds > 600:
            warnings.add(f"the song is {seconds / 60:.1f} minutes; Lost Ark scores end at 10 minutes")
        if any(s["of"] > 1 for s in scores):
            warnings.add("a Lost Ark score is one song: tracks longer than 5000 characters or 1000 notes were split into parts; "
                         "simplify them (fewer notes, longer default lengths) or keep only the first part")
        if len(tempo) > 1:
            warnings.add("Lost Ark plays one BPM for the whole score: the tempo and its changes are written in the first track's melody "
                         "only")
    unchecked = [f"'{s['track']}' ({s['instrument']}, {s['range']['lowest']}-{s['range']['highest']})" for s in scores
                 if s["range"].get("status") == "unknown" and s["part"] == 1]
    if unchecked and game in RANGES:
        warnings.add(f"instrument ranges not known here, not checked: {', '.join(unchecked)}; check in the game that no note is greyed out")
    if repairs:
        warnings.add(f"--range octave moved {len(repairs)} notes by octaves into their instruments' ranges (listed in 'repairs'); the spec "
                     "keeps the original notes")
    return {"game": game, "title": rules["title"], "about": rules["about"], "together": rules["together"], "scores": scores,
            "warnings": sorted(warnings),
            "quantized": {"notes": moved, "of": total, "maxBeats": round(worst[0], 4), "maxMs": round(worst[1], 1)},
            "repairs": repairs, "merged": merges}


def _instrument(game, track, notes, chosen, warnings):
    """(game instrument, its known range or None) for a track: the user's choice, else the suggestion that fits the notes."""
    if track["drums"]:
        return suggest_instrument(game, track), None
    keys = [n[2] for n in notes]
    first = suggest_instrument(game, track)
    instrument = (chosen or {}).get(track["name"]) or suggest_instrument(game, track, keys)
    bounds = playable(game, instrument)
    if instrument != first and not (chosen or {}).get(track["name"]):
        outside = _outside(keys, playable(game, first))
        warnings.add(f"track '{track['name']}': suggested {instrument} instead of {first}: {len(outside)} notes ({note_name(min(outside))}"
                     f"-{note_name(max(outside))}) are outside {first}'s range {_span(playable(game, first))} (to keep {first}: "
                     f"--instrument \"{track['name']}={first}\" --range octave)")
    return instrument, bounds


def _span(bounds):
    return f"{note_name(bounds[0][0])}-{note_name(bounds[1][0])}"


def _range_row(game, instrument, keys, bounds, drums):
    if drums or not keys:
        return {"status": "drums" if drums else "empty"}
    row = {"lowest": note_name(min(keys)), "highest": note_name(max(keys))}
    if bounds is None:
        return dict(row, status="unknown")
    outside = _outside(keys, bounds)
    return dict(row, status="outside" if outside else "ok", playable=_span(bounds), outside=len(outside),
                how=[bounds[0][1], bounds[1][1]])


def _seconds(meta):
    seconds, cursor, current = 0.0, 0.0, meta["bpm"]
    for c in sorted(meta["tempo"], key=lambda c: c["Beat"]):
        seconds += (c["Beat"] - cursor) * 60 / current
        cursor, current = c["Beat"], c["Bpm"]
    return seconds + (meta["loop"] - cursor) * 60 / current


def _nodes(text):
    """Notes as a game counts them, conservatively: every note letter or n code (each tied piece too) and every t and v command."""
    return sum(text.count(c) for c in "abcdefgntv")


def _fits(texts, nodes, rules):
    if rules["parts"] is not None:
        return all(len(text) <= limit for text, limit in zip(texts, rules["parts"]))
    return sum(len(t) for t in texts) <= rules["total"] and nodes <= rules["notes"]


def _check(texts, group, a, b, drums, rules, letters=False):
    """The written score read back with the game's profile (only lengths the game keeps, no ties on drums, drum parts with n codes
    only, or with note names only when letters); every note must be where the writer meant it. A failure is a bug in the writer,
    never something to paste into the game."""
    back = read("MML@" + ",".join(texts) + ";", rules)
    if len(back["voices"]) != len(group):
        raise MmlError(f"internal error: {len(group)} voices were written and {len(back['voices'])} read back")
    for i, (text, voice, notes) in enumerate(zip(texts, group, back["voices"])):
        if drums and re.search(r"[n&]" if letters else r"[a-g&]", text):
            raise MmlError(f"internal error: drum voice {i + 1} has {'n codes' if letters else 'note letters'} or ties: {text[:60]}")
        expected = [(round((max(s, a) - a) / TICKS, 6), round((min(e, b) - max(s, a)) / TICKS, 6), k + 12 if drums else k)
                    for s, e, k, _ in voice if e > a and s < b]
        got = [(n[0], n[1], n[2]) for n in notes]
        if drums:
            expected, got = [(x[0], x[2]) for x in expected], [(x[0], x[2]) for x in got]
        if expected != got:
            wrong = next((x, y) for x, y in zip(expected + [None] * len(got), got + [None] * len(expected)) if x != y)
            raise MmlError(f"internal error: voice {i + 1} reads back differently from what was written (expected {wrong[0]}, "
                           f"read {wrong[1]})")


def _segments(group, bars, end, tempo, drums, drum_map, rules, dynamics="coarse", carry=None):
    """The voices as one score, or as consecutive parts split at bar lines where the score is over the game's limits. carry: the voice
    that holds the tempo for every track (games with one BPM), or None (each voice writes its own tempo where the game wants it)."""
    def render(a, b):
        texts, count, nodes = [], 0, 0
        for i, voice in enumerate(group):
            text, n = write_voice(voice, a, b, tempo, drums, drum_map, dynamics, rules["denominators"], rules["sharp"],
                                  with_tempo=rules["tempo"] == "every" or i == carry, carry=i == carry)
            texts.append(text)
            count += n
            nodes += _nodes(text)
        return texts, count, nodes

    out, start_index = [], 0
    while start_index < len(bars) - 1:
        a, best = bars[start_index], None
        lo, hi = start_index + 1, len(bars) - 1
        while lo <= hi:                                          # the longest run of bars that still fits
            mid = (lo + hi) // 2
            texts, count, nodes = render(a, bars[mid])
            if _fits(texts, nodes, rules):
                best, lo = (mid, texts, count, nodes), mid + 1
            else:
                hi = mid - 1
        if best is None:                                         # one bar alone is over the limit: keep it and say so
            best = (start_index + 1,) + render(a, bars[start_index + 1])
        stop, texts, count, nodes = best
        plays = any(re.search(r"[a-gn]", text) for text in texts)
        if plays or (carry is not None and texts[carry].count("t") > 1):    # skip parts with nothing to play (or tempo to carry)
            _check(texts, group, a, bars[stop], drums, rules)
            out.append({"mml": "MML@" + ",".join(texts) + ";", "chars": [len(t) for t in texts], "notes": count, "nodes": nodes,
                        "bars": [start_index + 1, stop], "start": a / TICKS, "end": bars[stop] / TICKS, "fits": _fits(texts, nodes, rules)})
        start_index = stop
    return out


def text_file(result, meta):
    """A plain-text sheet: one block per score, ready to copy into the game."""
    rules = GAMES[result["game"]]
    lines = [f"# {meta['title']} — {result['title']} MML", f"# {result['about']}", "# Paste each MML@...; block into its own score "
             "(or each voice into melody / chord 1 / chord 2)."]
    if result.get("together"):
        lines.append("# Every score starts at bar 1: start them all together. A score whose notes come in later begins with rests.")
    lines.append("")
    for s in result["scores"]:
        part = ("" if s["of"] == 1 else f" (part {s['part']}/{s['of']}, bars {s['bars'][0]}-{s['bars'][1]})" if not result.get("together") else
                f" (score {s['part']} of {s['of']} for this track, played together; its notes are in bars {s['bars'][0]}-{s['bars'][1]})")
        size = "+".join(str(c) for c in s["chars"])
        count = f"{s['notes']} notes" + (f" ({s['nodes']} of {rules['notes']} counting ties, t and v)" if rules["notes"] else "")
        r = s.get("range") or {}
        span = (f" — range {r['playable']}: {r['outside']} NOTES OUTSIDE, NOT PLAYED" if r.get("status") == "outside" else
                f" — notes {r['lowest']}-{r['highest']} inside {r['playable']}" if r.get("status") == "ok" else
                " — instrument range not checked" if r.get("status") == "unknown" and result["game"] in RANGES else "")
        lines += [f"## {s['track']}{part} — {s['instrument']} — {size} characters, {count}" + ("" if s["fits"] else " (OVER THE LIMIT)")
                  + span, s["mml"], ""]
    if result["warnings"]:
        lines += ["# Notes:"] + [f"# - {w}" for w in result["warnings"]]
    return "\n".join(lines) + "\n"


_TOKEN = re.compile(r"[tvo]\d+|l\d+\.?|[<>&]|[a-g][#+-]?\d*\.?|n\d+|r\d*\.?")


def read(text, game=None):
    """{"voices": [[[beat, duration, key, velocity]]], "tempo": [(voice, beat, bpm)]} from an MML@a,b,c; string (ties merged; an n code
    is the MIDI key minus 12). game (a GAMES name or profile) reads strictly, as that game would keep it: unknown text, a length outside
    the game's denominators or a tie between different notes raises MmlError instead of being read anyway."""
    profile = GAMES[game] if isinstance(game, str) else game
    allowed = {token for _, token in _length_table(profile["denominators"])} if profile else None
    body = re.sub(r"^\s*MML@|;\s*$", "", text.strip()).lower()
    voices_out, tempo = [], []
    for index, part in enumerate(body.split(",")):
        part = re.sub(r"\s+", "", part)
        tokens = _TOKEN.findall(part)
        if profile and "".join(tokens) != part:
            raise MmlError(f"voice {index + 1}: text the game does not read: {part[:60]}")
        notes, beat, octave, length, volume, tied = [], Fraction(0), 4, Fraction(1), 8, False   # defaults: o4, l4 (one beat), v8
        default = "4"                                                # the l in force, as written

        def dur(digits, dotted, token):
            if allowed is not None and (digits or dotted) and (digits or default) + dotted not in allowed:
                raise MmlError(f"voice {index + 1}: length '{token}'{'' if digits else f' (after l{default})'} is not one the game keeps "
                               f"({', '.join(sorted(allowed, key=lambda t: (int(t.rstrip('.')), t)))})")
            d = Fraction(4, int(digits)) if digits else length
            return d * Fraction(3, 2) if dotted else d

        for token in tokens:
            c = token[0]
            if c in "cdefgab" or c == "n":
                if c == "n":
                    key, d = int(token[1:]) + 12, length
                else:
                    m = re.match(r"[a-g]([#+-]?)(\d*)(\.?)", token)
                    key = (octave + 1) * 12 + "c d ef g a b".index(c) + {"": 0, "#": 1, "+": 1, "-": -1}[m.group(1)]
                    d = dur(m.group(2), m.group(3), token)
                if tied and notes and notes[-1][2] == key:
                    notes[-1][1] += d
                else:
                    if tied and profile:
                        raise MmlError(f"voice {index + 1}: a tie joins two different notes before '{token}'")
                    notes.append([beat, d, key, volume / 15])
                beat += d
                tied = False
            elif c == "r":
                m = re.match(r"r(\d*)(\.?)", token)
                beat += dur(m.group(1), m.group(2), token)
                tied = False
            elif c == "l":
                m = re.match(r"l(\d+)(\.?)", token)
                length, default = dur(m.group(1), m.group(2), token), m.group(1) + m.group(2)
            elif c == "o":
                octave = int(token[1:])
            elif c == "v":
                volume = int(token[1:])
            elif c == "t":
                tempo.append((index, float(beat), int(token[1:])))
            elif c == ">":
                octave += 1
            elif c == "<":
                octave -= 1
            elif c == "&":
                tied = True
        voices_out.append([[round(float(b), 6), round(float(d), 6), k, v] for b, d, k, v in notes])
    return {"voices": voices_out, "tempo": tempo}


def parse(text, game=None):
    """Notes [beat, duration, key, velocity] per part of an MML@a,b,c; string (see read; t is ignored for timing)."""
    return read(text, game)["voices"]


# Kit sounds back to General MIDI keys, for the spec that plays the MML.
GM_OF_SOUND = {"kick": 36, "lowTom": 45, "snare": 38, "rimshot": 39, "sidestick": 37, "ghostSnare": 38, "lowMidTom": 47, "highTom": 50,
               "openHat": 46, "closedHat": 42, "pedalHat": 44, "crash": 49, "crashChoke": 55, "ride": 51, "rideBell": 53}
_NOT_IN_GAME_SPEC = ("sections", "patterns", "notes", "tempo", "chords", "keys", "swing", "swingGrid", "meterChanges", "variationSeed",
                     "regions", "masterAutomation")
_NOT_IN_GAME_TRACK = ("transpose", "velocity", "expression", "automation", "ignoreSwing")


def game_spec(result, spec, meta):
    """A spec that plays the exported MML as the game reads it (the final notes, lengths, volumes and tempo, read back strictly), with
    the original spec's instruments and track settings: render it to compare with the original WAV, which plays the original timing."""
    game, rules = result["game"], GAMES[result["game"]]
    kit = {n + 12: sound for sound, n in DRUM_N["lostark" if game == "lostark" else "mabinogi"].items()}
    notes, tempo, silent = {}, {}, 0
    for s in result["scores"]:
        back = read(s["mml"], game)
        bounds = None if s["drums"] else playable(game, s["instrument"])
        for voice in back["voices"]:
            for b, d, k, v in voice:
                if bounds and not bounds[0][0] <= k <= bounds[1][0]:
                    silent += 1                                   # greyed out in the game: silent, the timeline stays
                    continue
                if v <= 0:
                    continue
                notes.setdefault(s["source"], []).append([round(b + s["start"], 6), round(d, 6), GM_OF_SOUND[kit[k]] if s["drums"] else k,
                                                         round(v, 4)])
        for _, b, bpm in back["tempo"]:
            tempo[round(b + s["start"], 6)] = bpm
    changes = []
    for beat in sorted(tempo):
        if not changes or changes[-1][1] != tempo[beat]:
            changes.append((beat, tempo[beat]))
    out = {k: v for k, v in spec.items() if k not in _NOT_IN_GAME_SPEC}
    out["title"] = f"{meta['title']} ({rules['title']} MML)"
    out["description"] = (f"plays the {rules['title']} MML as the game reads it (notewright mml --compare); the original spec plays the "
                          "original timing" + (f"; {silent} notes outside their instruments' ranges are left out, as the game does not "
                                                "play them" if silent else ""))
    if changes and changes[0][0] == 0:
        out["bpm"] = changes.pop(0)[1]
    if changes:
        out["tempo"] = [{"beat": b, "bpm": v} for b, v in changes]
    out["tracks"] = {}
    for name, t in (spec.get("tracks") or {}).items():
        if name in notes:
            t = {"instrument": t} if isinstance(t, str) else t
            out["tracks"][name] = {k: v for k, v in t.items() if k not in _NOT_IN_GAME_TRACK}
    out["notes"] = {name: {"notes": sorted(n)} for name, n in notes.items()}
    return out
