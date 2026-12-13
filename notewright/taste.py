"""Opt-in local listening notes and personal scale-degree checks. Never put feedback in song metadata."""
import bisect
from datetime import date
import json
import os
from pathlib import Path
import re
import tempfile

from . import paths, theory
from .notes import name as note_name


def _file():
    return paths.home() / "taste.json"


def _load():
    p = _file()
    if not p.is_file():
        return {}
    state = json.loads(p.read_text(encoding="utf-8-sig"))
    if (not isinstance(state, dict) or not isinstance(state.get("source", ""), str)
            or not isinstance(state.get("entries", []), list)
            or not all(isinstance(e, dict) and isinstance(e.get("feedback"), str)
                       and isinstance(e.get("avoid", []), list)
                       and all(isinstance(x, str) and re.fullmatch("[1-7]{3,16}", x) for x in e.get("avoid", []))
                       for e in state.get("entries", []))):
        raise ValueError("Invalid taste.json. Check the local profile before editing it.")
    return state


def _read(path):
    p = Path(path)
    if p.suffix.lower() not in (".md", ".txt") or not p.is_file() or p.stat().st_size > 512 * 1024:
        raise ValueError("Use a readable UTF-8 .md or .txt listening log up to 512 KiB.")
    return p.read_text(encoding="utf-8-sig")


def update(action, value=None, song="", avoid=()):
    state = _load()
    if action == "link":
        p = Path(value).expanduser().resolve()
        _read(p)
        state["source"] = str(p)
    elif action == "unlink":
        state.pop("source", None)
    elif action == "add":
        if not value.strip() or len(value) > 2000 or len(song) > 200:
            raise ValueError("Use 1–2000 characters of feedback and a title up to 200 characters.")
        patterns = list(dict.fromkeys(re.sub(r"[- ,]", "", p) for p in avoid))
        if any(not re.fullmatch("[1-7]{3,16}", p) for p in patterns):
            raise ValueError("Use 3–16 scale degrees (1–7) per --avoid.")
        entry = dict(date=date.today().isoformat(), song=song, feedback=value, avoid=patterns)
        if not state.get("entries") or state["entries"][-1] != entry:
            state.setdefault("entries", []).append(entry)
    else:
        raise ValueError("Unknown taste action")
    path = _file()
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        json.dump(state, f, ensure_ascii=False, indent=2)
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def brief(full=False):
    """Read on every invocation, even when setup uses a cached runtime test."""
    try:
        state = _load()
    except (OSError, ValueError):
        return {"status": "profile-unreadable"}
    entries = state.get("entries", [])
    if not entries and not state.get("source"):
        return {"status": "off"}
    out = {"status": "local", "recent": list(reversed(entries if full else entries[-8:])),
           "avoid": sorted({x for e in entries for x in e.get("avoid", [])})}
    if state.get("source"):
        try:
            text = _read(state["source"])
        except (OSError, ValueError):
            out["status"] = "source-unavailable"
        else:
            out["status"] = "linked"
            out["log"] = text if full or len(text) <= 12000 else text[:3000] + "\n[…]\n" + text[-9000:]
            out["truncated"] = len(out["log"]) < len(text)
    return out


def _top(notes):
    # Treat small rolled attacks as a single chord and keep its highest pitch.
    out = []
    for beat, length, pitch, _ in sorted(notes):
        if out and beat - out[-1][0] < .08:
            if pitch > out[-1][2]:
                out[-1] = (out[-1][0], length, pitch)
        else:
            out.append((beat, length, pitch))
    return out


def _matches(notes, patterns, starts):
    """Search a literal melody and two reductions. Do not join distant phrases or cross key changes."""
    seen = set()
    for minimum in (0, .5, .75):
        line = [n for n in notes if n[1] >= minimum]
        for collapse in (False, True):
            seq = []
            for n in line:
                if collapse and seq and n[2] == seq[-1][2] and n[0] - seq[-1][0] <= 2:
                    continue
                seq.append(n)
            digits = "".join(n[3] for n in seq)
            for pattern in patterns:
                pos = digits.find(pattern)
                while pos >= 0:
                    window = seq[pos:pos + len(pattern)]
                    code = (pattern, window[0][0], window[-1][0])
                    if code not in seen and all(y[0] - x[0] - x[1] <= 2 for x, y in zip(window, window[1:])):
                        seen.add(code)
                        yield {"degrees": pattern, "fromBar": bisect.bisect_right(starts, window[0][0] + .08),
                               "toBar": bisect.bisect_right(starts, window[-1][0] + .08),
                               "beats": [n[0] for n in window], "notes": [note_name(n[2]) for n in window],
                               "minimumBeats": minimum, "collapsedRepeats": collapse}
                    pos = digits.find(pattern, pos + 1)


def review(meta, lead):
    """Return musical evidence only. Never echo the source path or the listener's words in check/render."""
    try:
        state = _load()
    except (OSError, ValueError):
        return {"status": "profile-unreadable"}
    patterns = sorted({p for e in state.get("entries", []) for p in e.get("avoid", [])})
    if not patterns:
        return None
    changes = [(0, meta.get("key"))] + [(c["beat"], c["key"]) for c in meta.get("keys", [])]
    changes.sort(key=lambda x: x[0])
    starts = meta["barStarts"]
    result = {"checked": [], "matches": [], "skippedKeyRegions": []}
    for (a, key), end in zip(changes, [b for b, _ in changes[1:]] + [meta["loop"]]):
        if end <= a:
            continue
        scale = theory.Key.parse(key) if key else None
        if not scale or len(scale.scale) != 7:
            result["skippedKeyRegions"].append([a, end])
            continue
        degrees = {(scale.tonic + s) % 12: str(i + 1) for i, s in enumerate(scale.scale)}
        for track in meta["tracks"]:
            if track["drums"] or track.get("mute") or not track["notes"]:
                continue
            if track["name"] != lead and track.get("layer") != "Melody":
                continue
            line = [(b, d, p, degrees.get(p % 12, "x")) for b, d, p in _top(track["notes"]) if a <= b + .08 < end]
            if not line:
                continue
            if track["name"] not in result["checked"]:
                result["checked"].append(track["name"])
            for match in _matches(line, patterns, starts):
                result["matches"].append(dict(match, track=track["name"], key=key))
    return result
