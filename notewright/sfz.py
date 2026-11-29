"""SFZ subset reader (with ARIA's #define and #include): <control>/<global>/<master>/<group>/<region> with sample, key/lokey/hikey/pitch_keycenter (numbers or
note names), lovel/hivel, volume, tune, transpose, ampeg_attack/release, default_path, seq_length/seq_position,
sw_* key switches (only the default articulation is kept), trigger (release triggers are skipped), controller-triggered
regions (on_locc/on_hicc, lokey=-1: pedal noises, skipped) and loop_mode=one_shot (the
sample plays to its end: a long release stands in, since the engine releases notes at their note-off)."""
import re
from pathlib import Path

from .notes import note_number

HEADER = re.compile(r"<(\w+)>")
OPCODE = re.compile(r"([A-Za-z0-9_]+)=")


def _strip_comments(text):
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    return re.sub(r"//[^\n]*", " ", text)


def _opcodes(chunk):
    """Opcode values may contain spaces (sample paths): a value runs until the next 'name=' or line end."""
    found = {}
    for line in chunk.splitlines():
        matches = list(OPCODE.finditer(line))
        for i, m in enumerate(matches):
            end = matches[i + 1].start() if i + 1 < len(matches) else len(line)
            found[m.group(1)] = line[m.end():end].strip()
    return found


def _key(value, default):
    if value is None or value == "":
        return default
    n = note_number(value)
    return default if n is None else n


def _cc_triggered(r):
    """A region played by a controller (on_locc64=126: a sustain-pedal noise) or by no key at all (lokey=-1): not a note."""
    if any(k.startswith(("on_locc", "on_hicc")) for k in r):
        return True
    return any(str(r.get(k, "")).strip() == "-1" for k in ("key", "lokey", "hikey"))


DEFINE = re.compile(r"^\s*#define\s+(\$\w+)\s+(.*?)\s*$")
INCLUDE = re.compile(r'^\s*#include\s+"([^"]+)"\s*$')


def _substitute(line, defines):
    for name in sorted(defines, key=len, reverse=True):      # $EXTRA before $EXT
        line = line.replace(name, defines[name])
    return line


def _expand(path, root, defines, chain, included):
    """The SFZ text with ARIA's preprocessor applied: #define $NAME value replaces $NAME in the lines after it (a later #define
    redefines it), #include "file" inserts that file (relative to the including file, else to the main file's folder)."""
    lines = []
    for line in _strip_comments(path.read_text(encoding="utf-8", errors="replace")).splitlines():
        m = DEFINE.match(line)
        if m:
            defines[m.group(1)] = _substitute(m.group(2), defines)
            continue
        m = INCLUDE.match(line)
        if m:
            name = _substitute(m.group(1), defines).replace("\\", "/")
            target = next((c for c in (path.parent / name, root / name) if c.is_file()), None)
            if target is None:
                raise ValueError(f"{path.name}: #include \"{name}\" not found")
            target = target.resolve()
            if target in chain:
                raise ValueError(f"{path.name}: circular #include of {target.name}")
            included.add(target)
            lines.append(_expand(target, root, defines, chain | {target}, included))
            continue
        lines.append(_substitute(line, defines))
    return "\n".join(lines)


def includes(path):
    """The files an SFZ pulls in with #include (resolved paths): they are parts of that instrument, not instruments of their own."""
    path, found = Path(path).resolve(), set()
    _expand(path, path.parent, {}, {path}, found)
    return found


def parse(path, skipped=None):
    """Playable regions of an SFZ. skipped (a dict) counts what was left out ('release' triggers, 'controller' regions) and lists
    their 'samples' as written."""
    path = Path(path)
    text = _expand(path.resolve(), path.resolve().parent, {}, {path.resolve()}, set())
    control, scopes, regions = {}, {"global": {}, "master": {}, "group": {}}, []
    pieces = HEADER.split(text)
    for i in range(1, len(pieces), 2):
        header, body = pieces[i].lower(), _opcodes(pieces[i + 1])
        if header == "control":
            control.update(body)
        elif header in ("global", "master", "group"):
            scopes[header] = dict(body)
            if header == "global":
                scopes["master"], scopes["group"] = {}, {}
            elif header == "master":
                scopes["group"] = {}
        elif header == "region":
            merged = {**scopes["global"], **scopes["master"], **scopes["group"], **body}
            regions.append(merged)
    base = path.parent / control.get("default_path", "").replace("\\", "/")
    defaults = [r for r in regions if r.get("sw_default")]
    default_switch = _key(defaults[0].get("sw_default"), None) if defaults else None
    result = []
    for r in regions:
        if "sample" not in r:
            continue
        why = "release" if r.get("trigger", "attack") != "attack" else "controller" if _cc_triggered(r) else None
        if why:
            if skipped is not None:
                skipped[why] = skipped.get(why, 0) + 1
                skipped.setdefault("samples", []).append(r["sample"].replace("\\", "/"))
            continue
        if "sw_last" in r and default_switch is not None and _key(r["sw_last"], None) != default_switch:
            continue
        key = _key(r.get("key"), None)
        lo = _key(r.get("lokey"), key if key is not None else 0)
        hi = _key(r.get("hikey"), key if key is not None else 127)
        center = _key(r.get("pitch_keycenter"), key if key is not None else 60)
        center -= int(float(r.get("transpose", 0) or 0))
        result.append({
            "sample": str((base / r["sample"].replace("\\", "/")).resolve()),
            "lo": lo, "hi": hi, "key": center,
            "lovel": int(float(r.get("lovel", 0))), "hivel": int(float(r.get("hivel", 127))),
            "volume": float(r.get("volume", 0) or 0), "tune": float(r.get("tune", 0) or 0),
            "seq": int(float(r.get("seq_position", 1) or 1)),
            "attack": float(r["ampeg_attack"]) if "ampeg_attack" in r else None,
            "release": float(r["ampeg_release"]) if "ampeg_release" in r else None,
            "oneShot": r.get("loop_mode", "").strip().lower() == "one_shot",
        })
    return result


ONE_SHOT_RELEASE = 8.0          # the longest track release: a one-shot (drum, cymbal) rings to its end after a short note


def envelope(regions, release=.3):
    """(attack, release) for an instrument from its regions: the first ampeg_attack / ampeg_release, else 0.005 s and, for a
    one-shot instrument (loop_mode=one_shot), ONE_SHOT_RELEASE so cymbals and toms are not cut off by short notes."""
    attack = next((r["attack"] for r in regions if r.get("attack") is not None), .005)
    explicit = next((r["release"] for r in regions if r.get("release") is not None), None)
    if explicit is None:
        explicit = ONE_SHOT_RELEASE if regions and any(r.get("oneShot") for r in regions) else release
    return attack, explicit
