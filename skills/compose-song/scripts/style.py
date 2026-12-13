"""Draw writing prompts, inspect chord timing or compare MIDI lines. No persistent history."""
import argparse
import json
import math
from pathlib import Path
import random
import secrets
import struct
import sys


# One digit per axis in a v1 code. Keep the order stable.
AXES = {
    "pulse": (
        "leave the downbeat open, answer it late",
        "drive through short pickups into a strong landing",
        "alternate a busy bar with a nearly empty reply",
        "keep a steady low pulse under displaced upper accents",
        "stretch a repeating accent group across the bar line",
        "trade accented attacks between two registers",
    ),
    "hook": (
        "repeat a pitch in bursts, break away on the last attack",
        "open with a long falling leap, climb back in short steps",
        "delay the entrance, then rise to a single sustained note",
        "orbit one pitch with short neighbours and a long gap",
        "split a wide arch into a question and a clipped reply",
        "shorten a descending cell on each return",
    ),
    "harmony": (
        "hold a bass pedal while upper voices change",
        "slow the changes until a quick turnaround",
        "let a moving bass reinterpret a held top note",
        "delay the expected resolution across a phrase boundary",
        "alternate two centres by shifting a shared sonority",
        "change one inner voice at a time under the motif",
    ),
    "texture": (
        "interlock short fragments, leaving a single line between them",
        "frame a dry foreground with long distant replies",
        "move the lead from low to high while the support stays still",
        "start in unison and let an independent counterline peel off",
        "give the lowest voice the tune and punctuate above it",
        "turn the accompaniment figure into the lead as the top line rests",
    ),
    "form": (
        "state the theme immediately, return with a changed ending",
        "let fragments accumulate before the full statement",
        "alternate a recurring tag with episodes of unequal length",
        "develop one idea continuously, retaining its opening rhythm",
        "interrupt a long phrase with a short contrasting middle, then finish it",
        "let each phrase ending launch the next, overlapping entries",
    ),
    "arc": (
        "peak early, spend the rest unwinding",
        "make the focal moment the quietest and most exposed",
        "build two waves with different heights and a valley between",
        "hold the intensity steady while the colour turns inside out",
        "save the widest register and strongest attack for the final return",
        "crest in the middle, then remove parts in reverse order",
    ),
}


# Alternative treatments indexed by the same harmony digit. Preserve the v1 draw and its other axes.
RAPID = (
    "hold a pedal, move a chromatic inner line through four sonorities, release to a new bass",
    "compress a circle of applied dominants into the turnaround, then hold the arrival",
    "keep the hook still over a descending bass, alternating inversions and passing diminished chords",
    "interrupt the cadence with a deceptive landing, then use a secondary ii-V back to the target",
    "pivot on a shared melody note, tonicize a distant chord and return by a substitute dominant",
    "turn a major IV into minor iv, thread a backdoor dominant under the sustained hook and resolve",
)


def draw(seed, locked, avoid, rapid=False):
    rng = random.Random(seed)
    rows = [{"code": "v1-"} for _ in range(3)]
    for i, (axis, choices) in enumerate(AXES.items()):
        if rapid and axis == "harmony":
            choices = RAPID
        used = {code[3 + i] for code in avoid}
        available = [str(j) for j in range(len(choices)) if str(j) not in used]
        digits = ["x"] * 3 if axis in locked else rng.sample(available, 3)
        for row, digit in zip(rows, digits):
            row["code"] += digit
            if digit != "x":
                row[axis] = choices[int(digit)]
    result = {"seed": seed, "locked": locked, "avoid": avoid, "directions": rows}
    if rapid:
        result["rapid"] = True
    return result


def harmony(text, key, per, beats):
    """Time one written phrase. Count inversions separately from changes of upper harmony."""
    from notewright import theory
    if not all(math.isfinite(v) and v > 0 for v in (per, beats)):
        raise ValueError("per and beats must be finite positive quarter-note counts")
    steps = theory.progression(text, theory.Key.parse(key) if key else None, per)
    names = theory.PITCH_NAMES
    rows = []
    previous = None
    roots = changes = inversions = 0
    for chord, at, duration in steps:
        pitches = set(chord.pitch_classes)
        common = sorted(pitches & set(previous.pitch_classes)) if previous else []
        if previous is None or pitches != set(previous.pitch_classes):
            changes += 1
        elif chord.bass != previous.bass:
            inversions += 1
        if previous is None or chord.root != previous.root:
            roots += 1
        rows.append({"at": at, "length": duration, "chord": str(chord), "bass": names[chord.bass],
                     "tones": [names[n] for n in sorted(pitches)], "shared": [names[n] for n in common]})
        previous = chord
    length = rows[-1]["at"] + rows[-1]["length"]
    return {"beats": length, "fits": math.isclose(length, beats, abs_tol=1e-7),
            "remaining": round(beats - length, 7), "sonorityEvents": changes, "rootEvents": roots,
            "bassOnlyChanges": inversions, "slots": rows}


def line(path, name):
    from notewright import midiread
    tracks = [t for t in midiread.read(path)["tracks"] if t["name"] == name and not t["drums"]]
    if len(tracks) != 1:
        raise ValueError(f"{path}: expected one pitched track named {name!r}, found {len(tracks)}")
    # 1/12 of a quarter note keeps straight sixteenths and triplets. Compare the top voice.
    top = {}
    for beat, _, key, _ in tracks[0]["notes"]:
        tick = round(beat * 12)
        top[tick] = max(key, top.get(tick, key))
    return sorted(top.items())


def windows(notes):
    """Index five attacks by spacing and signed intervals, independent of key, tempo and intro."""
    result = {}
    for i in range(len(notes) - 4):
        chunk = notes[i:i + 5]
        key = tuple((b - a, q - p) for (a, p), (b, q) in zip(chunk, chunk[1:]))
        result.setdefault(key, []).append(chunk[0][0] / 12)
    return result


def compare(first, second):
    a, b = windows(first), windows(second)
    matches = [key for key in a if key in b]
    return {"windows": [max(0, len(notes) - 4) for notes in (first, second)],
            "distinctShared": len(matches) if a and b else None,
            "examples": [{"firstBeat": a[key][0], "secondBeat": b[key][0],
                          "gapsInTwelfths": [gap for gap, _ in key],
                          "semitones": [step for _, step in key]} for key in matches[:5]]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    draft = commands.add_parser("draw")
    draft.add_argument("--seed", type=int)
    draft.add_argument("--rapid", action="store_true", help="use rapid reharmonization ideas on the harmony axis")
    chart = commands.add_parser("harmony", help="inspect a chord string before writing the parts")
    chart.add_argument("progression")
    chart.add_argument("--per", type=float, required=True, help="quarter notes per slot")
    chart.add_argument("--beats", type=float, required=True, help="intended phrase length in quarter notes")
    chart.add_argument("--key", help="tonic and mode for numerals")
    draft.add_argument("--lock", action="append", choices=AXES, default=[])
    draft.add_argument("--avoid", action="append", default=[], metavar="CODE")
    check = commands.add_parser("compare")
    for name in ("first", "second"):
        check.add_argument(name, nargs=2, metavar=("MIDI", "TRACK"))
    args = parser.parse_args()
    if args.command == "draw":
        if len(args.avoid) > 3:
            draft.error("use the three most recent codes at most")
        for code in args.avoid:
            if (not code.startswith("v1-") or len(code) != 3 + len(AXES) or
                    any(d not in "x012345" for d in code[3:])):
                draft.error("expected a v1 code from draw")
        if set(args.lock) == set(AXES):
            draft.error("all axes fixed: follow the brief directly")
        if args.rapid and "harmony" in args.lock:
            draft.error("rapid reharmonization requires an open harmony axis")
        report = draw(secrets.randbits(32) if args.seed is None else args.seed, args.lock, args.avoid, args.rapid)
    elif args.command == "harmony":
        sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
        try:
            report = harmony(args.progression, args.key, args.per, args.beats)
        except ValueError as exc:
            chart.error(str(exc))
    else:
        sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
        try:
            report = compare(line(*args.first), line(*args.second))
        except (OSError, ValueError, IndexError, ZeroDivisionError, struct.error) as exc:
            check.error(str(exc))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
