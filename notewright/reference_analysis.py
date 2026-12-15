"""Extract compact evidence locally. The host supplies listening notes or citations separately."""
from collections import defaultdict
from importlib.util import find_spec
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET

from . import listen, midiread

AUDIO = {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".aiff", ".wma"}
SCORES = {".mid", ".midi", ".musicxml", ".xml"}


def decoder():
    binary = shutil.which("ffmpeg")
    if binary:
        return binary
    spec = find_spec("imageio_ffmpeg")
    if spec is None:
        return None
    for folder in spec.submodule_search_locations or ():
        for path in (Path(folder) / "binaries").glob("ffmpeg*"):
            if path.is_file() and os.access(path, os.X_OK) and (os.name != "nt" or path.suffix == ".exe"):
                return str(path)
    return None


def _audio(path):
    if path.suffix.lower() == ".wav":
        return listen.analyze(path)
    exe = decoder()
    if not exe:
        raise ValueError("Compressed audio needs ffmpeg. Provide a PCM WAV or install ffmpeg and resume.")
    with tempfile.TemporaryDirectory() as folder:
        wav = Path(folder) / "audio.wav"
        proc = subprocess.run([exe, "-nostdin", "-v", "error", "-protocol_whitelist", "file",
                               "-i", str(path), "-map", "0:a:0", "-ac", "2", "-ar", "44100",
                               "-c:a", "pcm_s16le", str(wav)], stdout=subprocess.DEVNULL,
                              stderr=subprocess.PIPE, timeout=300)
        if proc.returncode:
            raise ValueError(proc.stderr.decode("utf8", "replace")[:350] or "Audio decode failed")
        return listen.analyze(wav)


def _wave(path):
    summary, full = _audio(path)
    if summary["kind"] == "sound":
        return {"via": "wave", "overview": {k: summary[k] for k in ("seconds", "tone", "envelope", "pitch")}, "sections": []}
    tempo = summary["tempo"]
    if not tempo["confidence"]:
        tempo = {"bpm": None, "confidence": 0}
    elif tempo["confidence"] < .5:
        tempo["alternateBpm"] = [tempo["bpm"] / 2, tempo["bpm"] * 2]
    sections = []
    for row in summary["sections"]:
        section = {k: row[k] for k in ("seconds", "levelDb", "brightHz", "width", "bands")}
        if tempo["bpm"]:
            section.update({k: row.get(k) for k in ("bars", "onsetsPerBeat", "drumsPerBar", "chords")})
            lo, hi = row["bars"]
            section["similarBars"] = [[b["bar"], b["sameAs"]] for b in full["barsFull"]
                                      if lo <= b["bar"] <= hi and b.get("sameAs")]
        sections.append(section)
    return {"via": "wave", "overview": summary["overview"], "tempo": tempo,
            "keyEstimate": summary.get("key"), "keyConfidence": summary.get("keyConfidence"), "sections": sections}


def _score_track(name, measures):
    """Group simultaneous attacks, compare relative pitch contours and rhythmic patterns across bars."""
    contours, rhythms, rows = {}, {}, []
    for bar, notes in sorted(measures.items()):
        attacks = defaultdict(list)
        for beat, pitch, length in notes:
            attacks[round(beat, 4)].append((pitch, round(length, 4)))
        if not attacks:
            continue
        times = sorted(attacks)
        top = [max(p for p, _ in attacks[t]) for t in times]
        contour = tuple(p - top[0] for p in top)
        rhythm = tuple((t, tuple(sorted(d for _, d in attacks[t]))) for t in times)
        row = {"bar": bar, "attacks": len(times), "maxStack": max(map(len, attacks.values())),
               "range": [min(p for _, p, _ in notes), max(top)]}
        if len(times) >= 3:
            if contour in contours:
                row["sameContour"] = contours[contour]
            if rhythm in rhythms:
                row["sameRhythm"] = rhythms[rhythm]
            contours.setdefault(contour, bar)
            rhythms.setdefault(rhythm, bar)
        rows.append(row)
    return {"name": name, "bars": rows}


def _midi(path):
    midi = midiread.read(path)
    meter = list(midi["meter"])
    if meter[0][0] > 0:
        meter.insert(0, (0, 4, 4))
    tracks = []
    for track in midi["tracks"]:
        measures = defaultdict(list)
        start, number, size = 0, 1, 4
        changes = iter(meter)
        change = next(changes, None)
        for beat, duration, pitch, velocity in sorted(track["notes"]):
            while change and change[0] <= beat:
                offset, n, d = change
                number += round((offset - start) / size)
                start, size = offset, n * 4 / d
                if not 0.01 <= size <= 256:
                    raise ValueError("Invalid MIDI meter")
                change = next(changes, None)
            bar, local = divmod(beat - start, size)
            measures[number + int(bar)].append((local, pitch, duration))
        tracks.append(dict(_score_track(track["name"], measures), drums=track["drums"]))
    return {"via": "midi", "meter": meter, "tempoMap": midi["tempo"], "tracks": tracks}


def _xml(path):
    if path.stat().st_size > 64 * 1024 * 1024:
        raise ValueError("MusicXML exceeds 64 MiB")
    data = path.read_bytes()
    if b"<!ENTITY" in data.upper() or b"\x00" in data:
        raise ValueError("Use UTF-8 MusicXML without custom entities")
    root = ET.fromstring(data)
    for node in root.iter():
        node.tag = node.tag.split("}")[-1]
    if root.tag != "score-partwise":
        raise ValueError("Expected partwise MusicXML")
    names = {p.get("id"): p.findtext("part-name") for p in root.findall("part-list/score-part")}
    tracks = []
    for part in root.findall("part"):
        divisions, measures = 1, defaultdict(list)
        for index, measure in enumerate(part.findall("measure"), 1):
            cursor = last = 0
            for node in measure:
                if node.tag == "attributes":
                    divisions = float(node.findtext("divisions", divisions))
                    continue
                duration = float(node.findtext("duration", 0)) / divisions
                if node.tag in ("backup", "forward"):
                    cursor += duration if node.tag == "forward" else -duration
                elif node.tag == "note" and node.find("grace") is None:
                    if node.find("chord") is None:
                        last, cursor = cursor, cursor + duration
                    pitch = node.find("pitch")
                    if pitch is None or node.find("tie[@type='stop']") is not None:
                        continue
                    key = (int(pitch.findtext("octave")) + 1) * 12
                    key += (0, 2, 4, 5, 7, 9, 11)["CDEFGAB".index(pitch.findtext("step"))]
                    measures[index].append((last, key + float(pitch.findtext("alter", 0)), duration))
        tracks.append(_score_track(names.get(part.get("id")) or part.get("id"), measures))
    return {"via": "musicxml", "tracks": tracks}


def measure(path):
    ext = path.suffix.lower()
    if ext in AUDIO:
        return _wave(path)
    if ext not in SCORES:
        raise ValueError("Unsupported file type")
    result = _midi(path) if ext in {".mid", ".midi"} else _xml(path)
    if not any(t["bars"] for t in result["tracks"]):
        raise ValueError("No readable notes")
    return result


def transitions(data):
    """Evidence and possible applications are separate. No claims about taste."""
    for track in data.get("tracks", []):
        for row in track["bars"]:
            a, b = row.get("sameContour"), row.get("sameRhythm")
            if bool(a) == bool(b):
                continue
            where = f"{track['name']} · m.{a or b} → {row['bar']}"
            if a and not track.get("drums"):
                yield where, "상성부 상대 음정이 같고 리듬이 다름", "선율의 윤곽을 살리고 음 길이나 진입 위치를 바꿔 보기"
            elif b and not track.get("drums"):
                yield where, "같은 리듬에 다른 상성부 음정", "리듬을 남겨 두고 다른 음정으로 응답하기"
    sections = data.get("sections", [])
    for left, right in zip(sections, sections[1:]):
        where = f"{left['seconds'][0]}–{right['seconds'][1]}s @ {right['seconds'][0]}s"
        delta = right["levelDb"] - left["levelDb"]
        if abs(delta) >= 3:
            idea = "반주 층을 걷어 여백을 만들기" if delta < 0 else "앞 구간의 여백 뒤에 반주를 겹쳐 강약 대비 만들기"
            yield where, f"구간 평균 레벨 {delta:+.1f} dB", idea
        if left.get("onsetsPerBeat") and right.get("onsetsPerBeat") and abs(delta) < 3:
            ratio = right["onsetsPerBeat"] / left["onsetsPerBeat"]
            if ratio > 1.3 or ratio < .75:
                action = "촘촘하게" if ratio > 1 else "성기게"
                yield where, f"레벨 변화 {delta:+.1f} dB, 박당 어택 {ratio:.2f}배", f"음량을 유지하고 반주 리듬을 {action} 바꾸기"
        if abs(right["brightHz"] - left["brightHz"]) > 600 and abs(delta) < 3:
            direction = "밝게" if right["brightHz"] > left["brightHz"] else "어둡게"
            yield where, f"스펙트럼 중심 {left['brightHz']} → {right['brightHz']} Hz", f"음량을 유지하며 음색을 {direction} 전환하기"
