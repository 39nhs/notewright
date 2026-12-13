"""Draw contrasting writing prompts or compare two named MIDI lines. No persistent history."""
import argparse
import json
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


def draw(seed, locked, avoid):
    rng = random.Random(seed)
    rows = [{"code": "v1-"} for _ in range(3)]
    for i, (axis, choices) in enumerate(AXES.items()):
        used = {code[3 + i] for code in avoid}
        available = [str(j) for j in range(len(choices)) if str(j) not in used]
        digits = ["x"] * 3 if axis in locked else rng.sample(available, 3)
        for row, digit in zip(rows, digits):
            row["code"] += digit
            if digit != "x":
                row[axis] = choices[int(digit)]
    return {"seed": seed, "locked": locked, "avoid": avoid, "directions": rows}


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
        report = draw(secrets.randbits(32) if args.seed is None else args.seed, args.lock, args.avoid)
    else:
        sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
        try:
            report = compare(line(*args.first), line(*args.second))
        except (OSError, ValueError, IndexError, ZeroDivisionError, struct.error) as exc:
            check.error(str(exc))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
