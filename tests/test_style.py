"""Regression checks for the compose-song skill's planning and MIDI helper."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from notewright import midi

SCRIPT = Path(__file__).resolve().parents[1] / "skills" / "compose-song" / "scripts" / "style.py"


def invoke(*args, ok=True):
    run = subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], cwd=SCRIPT.parent,
                         text=True, capture_output=True)
    if ok:
        if run.returncode:
            raise AssertionError(run.stderr)
        return json.loads(run.stdout)
    if run.returncode != 2 or "Traceback" in run.stderr:
        raise AssertionError(run.stdout + run.stderr)


class StyleTests(unittest.TestCase):
    def test_draw(self):
        first = invoke("draw", "--lock", "form", "--lock", "pulse")
        self.assertEqual(first, invoke("draw", "--lock", "form", "--lock", "pulse", "--seed", first["seed"]))
        rows = first["directions"]
        self.assertEqual(len(rows), 3)
        flags = [item for row in rows for item in ("--avoid", row["code"])]
        later = invoke("draw", "--seed", 0, *flags)["directions"]
        for axis in ("form", "pulse"):
            self.assertTrue(all(axis not in row for row in rows))
            self.assertEqual(len({row[axis] for row in later}), 3)
        for axis in ("hook", "harmony", "texture", "arc"):
            self.assertEqual(len({row[axis] for row in rows + later}), 6)
        invoke("draw", "--avoid", "v1-000006", ok=False)
        invoke("draw", *flags, "--avoid", rows[0]["code"], ok=False)

    def test_rapid(self):
        args = ("draw", "--seed", 15, "--lock", "hook", "--lock", "pulse")
        ordinary = invoke(*args)
        rapid = invoke(*args, "--rapid")
        self.assertNotIn("rapid", ordinary)
        self.assertTrue(rapid["rapid"])
        self.assertEqual(invoke(*args), ordinary)  # a rapid draw cannot affect the next song
        self.assertEqual(rapid, invoke(*args, "--rapid"))
        self.assertEqual(len({r["harmony"] for r in rapid["directions"]}), 3)
        for old, new in zip(ordinary["directions"], rapid["directions"]):
            self.assertNotEqual(old.pop("harmony"), new.pop("harmony"))
            self.assertEqual(old, new)
        invoke(*args, "--rapid", "--lock", "harmony", ok=False)

    def test_harmony(self):
        phrase = "Eb Ebaug Eb6 Eb7 | Abmaj7:2 Gm7b5 C7b9 | Fm9:2 Bb7:2 | Ebmaj9:4"
        result = invoke("harmony", phrase, "--per", 1, "--beats", 16)
        self.assertTrue(result["fits"])
        self.assertEqual((result["sonorityEvents"], result["rootEvents"]), (10, 7))
        self.assertEqual(set(result["slots"][1]["shared"]), {"Eb", "G"})
        other = invoke("harmony", "I C/E C/E - G7:0.5", "--key", "C major", "--per", 2, "--beats", 8)
        self.assertFalse(other["fits"])
        self.assertEqual(other["remaining"], -1)
        self.assertEqual((other["sonorityEvents"], other["bassOnlyChanges"]), (2, 1))
        for chord, per in [("C", "nan"), ("C", -1), ("Q", 1)]:
            invoke("harmony", chord, "--per", per, "--beats", 4, ok=False)

    def test_midi(self):
        # Synthetic interval and onset fixtures, independent of the synth and renderer.
        def fixture(path, bpm, transpose, offset, ticks):
            notes = [[offset + tick / 12, .2, transpose + i * 2, .7] for i, tick in enumerate(ticks)]
            track = dict(name="Test line", drums=False, notes=notes, program=0, mute=False, pan=0)
            midi.write(path, dict(title="Fixture", meter=4, bpm=bpm, tempo=[], sections=[], tracks=[track]))

        with tempfile.TemporaryDirectory() as folder:
            a, b = Path(folder) / "a.mid", Path(folder) / "b.mid"
            ticks = [0, 6, 10, 14, 24, 30]
            fixture(a, 80, 60, 0, ticks)
            fixture(b, 140, 65, 8, ticks)
            args = ("compare", a, "Test line", b, "Test line")
            match = invoke(*args)
            self.assertEqual(match["distinctShared"], 2)
            self.assertEqual(match["examples"][0]["secondBeat"], 8)
            fixture(b, 140, 65, 8, [0, 6, 12, 14, 24, 30])
            self.assertEqual(invoke(*args)["distinctShared"], 0)
            fixture(b, 140, 65, 8, ticks[:4])
            self.assertIsNone(invoke(*args)["distinctShared"])
            invoke(*args[:-1], "Missing", ok=False)
            b.write_bytes(b"MThd")
            invoke(*args, ok=False)
