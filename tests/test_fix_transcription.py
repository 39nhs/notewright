"""Tests for the fix-transcription skill's helper scripts (python -m unittest discover -s tests). The MIDI and syntax tests need
only the standard library; the measurement tests need numpy and scipy and are skipped without them (CI has neither: run them
locally when the scripts change). No network, no renderer."""
import json
import math
import os
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
SKILL = PLUGIN / "skills" / "fix-transcription"
sys.path.insert(0, str(SKILL / "scripts"))
sys.dont_write_bytecode = True

import midi_io  # noqa: E402

try:
    import numpy as np
    import scipy  # noqa: F401
    import ear
except ImportError:
    np = ear = None

BPM, T0, SR = 120.0, 0.5, 44100
MELODY = [(0, 69), (4, 72), (8, 76), (12, 72)]      # (cell in the bar, pitch), the same in each of the four bars


class Skills(unittest.TestCase):
    def test_every_skill_has_frontmatter_and_working_links(self):
        for folder in sorted((PLUGIN / "skills").iterdir()):
            text = (folder / "SKILL.md").read_text(encoding="utf-8")
            head = re.match(r"---\nname: (\S+)\ndescription: (.+)\n---\n", text)
            self.assertTrue(head, folder.name)
            self.assertEqual(head.group(1), folder.name)
            for doc in [folder / "SKILL.md"] + sorted(folder.glob("reference/*.md")):
                for link in re.findall(r"\]\(([^)#]+\.md)(?:#[^)]*)?\)", doc.read_text(encoding="utf-8")):
                    if not link.startswith("http"):
                        self.assertTrue((doc.parent / link).exists(), "%s -> %s" % (doc.name, link))

    def test_helper_scripts_compile(self):
        tmp = tempfile.mkdtemp(prefix="notewright-test-fix-")
        try:
            for script in sorted((SKILL / "scripts").glob("*.py")):
                py_compile.compile(str(script), cfile=os.path.join(tmp, script.name + "c"), doraise=True)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_skill_names_no_command_the_tool_lacks(self):
        source = (SKILL / "scripts" / "ear.py").read_text(encoding="utf-8")
        have = set(re.findall(r"add\('([a-z]+)', cmd_", source))
        self.assertIn("start", have)
        table = (SKILL / "SKILL.md").read_text(encoding="utf-8").split("| Command |", 1)[1].split("\n\n", 1)[0]
        named = set()
        for row in table.splitlines()[2:]:
            named.update(re.findall(r"`([a-z]+)[ `]", row.split("|")[1]))
        self.assertTrue(named)
        self.assertEqual(named - have, set())
        self.assertEqual(have - named - {"prep"}, set())


class MidiIo(unittest.TestCase):
    def test_round_trip(self):
        tmp = tempfile.mkdtemp(prefix="notewright-test-fix-")
        try:
            song = {"tpq": 480, "tempos": [(0, 500000)], "timesigs": [(0, 3, 4)], "keysigs": [(0, 2, 0)],
                    "tracks": [{"name": "", "notes": [], "other": []},
                               {"name": "Lead", "other": [(0, bytes([0xC0, 80]))],
                                "notes": [{"t": 0, "d": 230, "p": 69, "v": 100, "ch": 0}, {"t": 240, "d": 470, "p": 72, "v": 78, "ch": 0}]},
                               {"name": "Drums", "other": [], "notes": [{"t": 480, "d": 60, "p": 36, "v": 64, "ch": 9}]}]}
            path = os.path.join(tmp, "x.mid")
            midi_io.save(path, song)
            back = midi_io.load(path)
            self.assertEqual(back["tpq"], 480)
            self.assertEqual(back["tempos"][0], (0, 500000))
            self.assertEqual(back["timesigs"][0][:2], (0, 3))
            lead, drums = [t for t in back["tracks"] if t["notes"]]
            self.assertEqual(lead["name"], "Lead")
            self.assertEqual([(n["t"], n["d"], n["p"], n["v"], n["ch"]) for n in lead["notes"]], [(0, 230, 69, 100, 0), (240, 470, 72, 78, 0)])
            self.assertEqual([(n["t"], n["p"], n["ch"]) for n in drums["notes"]], [(480, 36, 9)])
            self.assertAlmostEqual(midi_io.tick_to_sec(back)(960), 1.0, places=6)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


def make_song(folder, swing=None, pickup=False):
    """A four-bar recording made of sines (melody, a held bass note, a low thump on beats 1 and 3, a high tick on 2 and 4)
    and a transcription of it that lacks the E5 of bar 2 and has a note in bar 1 that is not in the audio."""
    cfg = {"title": "Take", "bpm": BPM, "num": 4, "t0": T0, "shift": T0, "mid": "take.mid"}
    if swing:
        cfg["swing"] = swing
    if pickup:
        cfg["pickup_beats"] = 1
    Path(folder, "song.json").write_text(json.dumps(cfg), encoding="utf-8")
    song = ear.Song(folder)
    x = np.zeros(int((T0 + 4 * song.barlen + 0.5) * SR))

    def add(t, seconds, freqs, amp, decay):
        n = int(seconds * SR)
        k = np.arange(n) / SR
        env = np.minimum(1.0, k / 0.004) * np.exp(-k / decay)
        a = int(t * SR)
        for f in freqs:
            x[a:a + n] += amp * env * np.sin(2 * math.pi * f * k)
    hz = lambda p: 440.0 * 2 ** ((p - 69) / 12.0)      # noqa: E731
    for bar in range(1, 5):
        for c, p in MELODY:
            add(song.cell_t(song.at(bar, c)), 0.42, [hz(p)], 0.2, 0.25)
        add(song.cell_t(song.at(bar, 0)), 1.9, [hz(45)], 0.2, 1.5)
        for c in (0, 8):
            add(song.cell_t(song.at(bar, c)), 0.2, [hz(p) for p in range(36, 48)], 0.05, 0.04)
        for c in (4, 12):
            add(song.cell_t(song.at(bar, c)), 0.05, [8000 + 250 * i for i in range(16)], 0.02, 0.01)
    from scipy.io import wavfile
    wavfile.write(os.path.join(folder, "original.wav"), SR, (np.clip(x, -1, 1) * 32767).astype(np.int16))
    lead = [ear.N(song.at(bar, c), 3, p) for bar in range(1, 5) for c, p in MELODY if (bar, c) != (2, 8)]
    lead.append(ear.N(song.at(1, 6), 2, 81))
    bass = [ear.N(song.at(bar, 0), 14, 45) for bar in range(1, 5)]
    drums = [ear.N(song.at(bar, c), 1, 36) for bar in range(1, 5) for c in (0, 8)]
    straight = ear.Song(folder)
    straight.off, straight.cfg = [0.0, 0.25, 0.5, 0.75], {}      # transcribers write swung notes on a straight grid, from time 0
    ear.write_midi(straight, [("piano", 0, 0, lead), ("bass", 33, 1, bass), ("drums", None, 9, drums)], os.path.join(folder, "take.mid"))
    return ear.Song(folder)


TUNE = [[69, 72, 76, 72, 74, 77, 81, 77], [67, 71, 74, 71, 72, 76, 79, 76], [65, 69, 72, 69, 71, 74, 77, 74], [64, 67, 71, 67, 69, 72, 76, 72]]


def make_long_song(folder):
    """Sixteen bars (a four-bar phrase four times) of decaying tones with an overtone, a held low note per bar, and a transcription with
    known mistakes: one note left out, one that is silent, one that is only an overtone, one held note written as sixteen short ones."""
    Path(folder, "song.json").write_text(json.dumps({"title": "Long", "bpm": BPM, "num": 4, "t0": T0, "shift": T0, "mid": "take.mid"}), encoding="utf-8")
    song = ear.Song(folder)
    x = np.random.default_rng(1).normal(0, 1e-4, int((T0 + 16 * song.barlen + 0.5) * SR))

    def add(cell, seconds, p, amp, decay):
        k = np.arange(int(seconds * SR)) / SR
        a, f = int(song.cell_t(cell) * SR), 440.0 * 2 ** ((p - 69) / 12.0)
        x[a:a + len(k)] += amp * np.minimum(1, k / 0.004) * np.exp(-k / decay) * (np.sin(2 * math.pi * f * k) + 0.15 * np.sin(4 * math.pi * f * k))
    lead, bass = [], []
    for bar in range(1, 17):
        for i, p in enumerate(TUNE[(bar - 1) % 4]):
            add(song.at(bar, 2 * i), 0.5, p, 0.15, 0.2)
            lead.append(ear.N(song.at(bar, 2 * i), 2, p))
        low = TUNE[(bar - 1) % 4][0] - 24
        add(song.at(bar, 0), 2.0, low, 0.2, 3.0)
        bass += [ear.N(song.at(bar, c), 1, low) for c in range(16)] if bar == 7 else [ear.N(song.at(bar, 0), 16, low)]
    from scipy.io import wavfile
    wavfile.write(os.path.join(folder, "original.wav"), SR, (np.clip(x, -1, 1) * 32767).astype(np.int16))
    lead = [n for n in lead if (n["c"], n["p"]) != (song.at(6, 4), 74)]
    lead += [ear.N(song.at(3, 5), 1, 90), ear.N(song.at(10, 0), 2, TUNE[1][0] + 12)]
    zero = ear.Song(folder)
    zero.cfg = {}
    ear.write_midi(zero, [("piano", 0, 0, lead), ("bass", 33, 1, bass)], os.path.join(folder, "take.mid"))
    return ear.Song(folder)


@unittest.skipIf(ear is None, "numpy and scipy are not installed")
class Draft(unittest.TestCase):
    def test_spec_roles_and_section_changes(self):
        names = ["Bells", "Synth lead", "Rhythm guitar", "Piano RH", "Piano LH", "Electric bass", "Drums"]
        self.assertEqual([ear.score_role(x) for x in names],
                         ["bells", "lead", "guitar", "keys", "keys", "bass", "drums"])
        with tempfile.TemporaryDirectory() as tmp:
            rules = {"Synth lead": {"blip": "2", "pad": "3-4"}}
            Path(tmp, "song.json").write_text(json.dumps({"bpm": 120, "num": 4, "score_roles": rules}))
            song = ear.Song(tmp)
            notes = [ear.N(i * 16, 1, 60) for i in range(5)]
            tracks = [("Synth lead", notes)]
            parts = list(ear.score_parts(song, tracks))
            self.assertEqual([(role, len(ns)) for _, role, ns in parts], [("lead", 2), ("blip", 1), ("pad", 2)])
            song.cfg["score_roles"]["Synth lead"]["pad"] = "2-4"
            with self.assertRaisesRegex(SystemExit, "overlapping"):
                list(ear.score_parts(song, tracks))

    def test_render_matches_rate_and_side(self):
        from scipy.io import wavfile
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "stereo.wav")
            x = np.sin(2 * np.pi * 440 * np.arange(48000) / 48000).astype(np.float32)
            wavfile.write(path, 48000, np.column_stack([x, -x]))
            y = ear._render(SimpleNamespace(sr=44100, side=True), path, 0)
            self.assertEqual(len(y), 44100)
            self.assertAlmostEqual(float(y.max()), 1, places=2)

    def test_draft_mends_known_mistakes_and_every_note_is_accounted_for(self):
        tmp = tempfile.mkdtemp(prefix="notewright-test-fix-")
        try:
            s = make_long_song(tmp)

            def run(*args):
                done = subprocess.run([sys.executable, str(SKILL / "scripts" / "ear.py"), tmp] + list(args),
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
                self.assertEqual(done.returncode, 0, done.stderr)
                return done.stdout
            run("draft")
            notes = [n for _, ns in ear.load_notes(os.path.join(tmp, "draft_notes.json")) for n in ns]
            have = {(n["c"], n["p"]): n for n in notes}
            self.assertIn((s.at(6, 4), 74), have, "the left-out note is back")
            self.assertLess(have[s.at(6, 4), 74]["v"], 100, "and marked as not transcribed")
            self.assertNotIn((s.at(3, 5), 90), have, "the silent note is gone")
            self.assertNotIn((s.at(10, 0), TUNE[1][0] + 12), have, "the overtone is gone")
            self.assertEqual([n["d"] for n in notes if n["p"] == TUNE[2][0] - 24 and s.bar_of(n["c"]) == 7], [16], "the chopped note is whole again")
            log = Path(tmp, "draft_log.txt").read_text(encoding="utf-8")
            for word in ("missed m6 c4 D5", "gone   m3 c5 F#6", "joined m7 c0 F2"):
                self.assertIn(word, log)
            truth = {(s.at(b, 2 * i), p) for b in range(1, 17) for i, p in enumerate(TUNE[(b - 1) % 4])} | {(s.at(b, 0), TUNE[(b - 1) % 4][0] - 24) for b in range(1, 17)}
            self.assertEqual(set(have), truth)
            self.assertIn("consistent", run("trace", "--file", "draft_notes.json", "--midi", "draft.mid"))
            self.assertFalse(Path(tmp, "fixed_notes.json").exists())
            ear.save_notes(os.path.join(tmp, "odd.json"), [("Lead", [ear.N(0, 2, 69, 100), ear.N(2, 2, 40, 100)]), ("Drums", [ear.N(0, 1, 77)])])
            self.assertIn("do not add up", run("trace", "--file", "odd.json"))
            self.assertIn("77 by 37", run("spec", "--file", "odd.json", "--out", "odd.spec.json"))
            run("spec", "--file", "draft_notes.json")
            spec = json.loads(Path(tmp, "spec.json").read_text(encoding="utf-8"))
            self.assertEqual(sum(len(v.split(" | ")) for v in spec["notes"].values()), len(notes))
            self.assertIn("D5+", run("diff", "2", "1,3", "--lo", "C4"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_side_signal_leaves_the_centre_out(self):
        tmp = tempfile.mkdtemp(prefix="notewright-test-fix-")
        try:
            t = np.arange(SR) / SR
            centre, left = np.sin(2 * math.pi * 440 * t) * 0.3, np.sin(2 * math.pi * 660 * t) * 0.1
            from scipy.io import wavfile
            path = os.path.join(tmp, "x.wav")
            wavfile.write(path, SR, np.stack([centre + left, centre], axis=1).astype(np.float32))
            side = ear.read_wav(path, side=True)[1]
            self.assertTrue(np.allclose(side, left / 2, atol=1e-6))
            wavfile.write(path, SR, centre.astype(np.float32))
            with self.assertRaises(SystemExit):
                ear.read_wav(path, side=True)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


@unittest.skipIf(ear is None, "numpy and scipy are not installed")
class Ear(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="notewright-test-fix-")
        cls.song = make_song(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_pitch_names(self):
        self.assertEqual(ear.pitch("A4"), 69)
        self.assertEqual(ear.pitch("F#2"), 42)
        self.assertEqual(ear.pitch("Bb1"), 34)
        self.assertEqual(ear.nn(61), "C#4")
        self.assertEqual(ear.bars_of("1-3,7"), [1, 2, 3, 7])

    def test_transcription_lands_on_its_cells(self):
        s = self.song
        cells = sorted((n["c"], n["p"]) for n in map(s.q, s.notes) if n["tr"] == 1)
        want = sorted([(s.at(bar, c), p) for bar in range(1, 5) for c, p in MELODY if (bar, c) != (2, 8)] + [(s.at(1, 6), 81)])
        self.assertEqual(cells, want)
        self.assertEqual(sorted({s.q(n)["c"] % 16 for n in s.drums}), [0, 8])

    def test_a_missing_note_is_heard_and_its_neighbour_is_not(self):
        s = self.song
        cell = s.at(2, 8)
        self.assertTrue(s.heard(76, cell))
        self.assertFalse(s.heard(76, cell + 2))
        self.assertEqual(sorted(s.hits(cell, 60, 84)), [76])
        self.assertEqual(sorted(s.hits(cell + 2, 60, 84)), [])
        self.assertGreater(s.level(76, cell), s.level(77, cell) + 12)

    def test_a_note_that_is_not_there_is_silent(self):
        s = self.song
        self.assertLess(s.level(81, s.at(1, 6)), -60)
        self.assertGreater(s.level(69, s.at(1, 0)), -40)

    def test_held_note_does_not_rise_again(self):
        s = self.song
        self.assertGreater(s.onset(45, s.at(1, 0))[1], 20)
        self.assertLess(s.onset(45, s.at(1, 2))[1], 3)
        self.assertGreater(s.sustain(45, s.at(1, 1), s.at(1, 6)), s.level(45, s.at(1, 15)))

    def test_kick_ruler_ignores_the_bass_note(self):
        s = self.song
        kk = [s.kk(s.at(2, c)) for c in range(16)]
        self.assertGreater(min(kk[0], kk[8]), max(kk[c] for c in range(16) if c not in (0, 8)) + 10)
        self.assertEqual([c for c in range(16) if s.is_kick(s.at(2, c), th=kk[8] - 3)], [0, 8])

    def test_high_band_finds_the_ticks(self):
        s = self.song
        hi = [s.hi_cell(s.at(3, c))[0] for c in range(16)]
        self.assertGreater(min(hi[4], hi[12]), max(hi[c] for c in range(16) if c not in (4, 12)) + 10)
        self.assertGreater(s.rise("hi", s.at(3, 4)), 10)

    def test_bars_that_repeat_sound_alike(self):
        s = self.song
        self.assertGreater(s.sim(1, 2), 0.97)
        self.assertGreater(s.sim(1, 2, lo=28, hi=48, steps=16), 0.97)

    def test_commands_run(self):
        def run(*args):
            done = subprocess.run([sys.executable, str(SKILL / "scripts" / "ear.py"), self.tmp] + list(args),
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            return done.stdout
        self.assertIn("0:A4/3[1]", run("dump", "1"))
        self.assertRegex(run("hear", "2", "--lo", "C4", "--hi", "C6"), r"8:E5\?")
        self.assertIn("only in the transcription: 6:A5", run("hear", "1", "--lo", "C4", "--hi", "C6"))
        self.assertIn("6:A5(", run("ghost", "--th", "-60"))
        self.assertIn("K", run("drums", "1").split()[1])
        self.assertIn("m2(", run("form", "--th", "0.9"))
        best = re.search(r"best: ([0-9.]+) BPM, beat phase ([0-9.]+) s", run("tempo", "--span", "1"))
        self.assertAlmostEqual(float(best.group(1)), BPM, delta=0.1)      # 8 seconds of audio cannot fix the tempo any closer
        self.assertLess(abs((float(best.group(2)) - T0 + 0.25) % 0.5 - 0.25), 0.02)
        self.assertIn("+0.5", run("offset", "--max", "2").splitlines()[0])

    def test_written_midi_keeps_swing_and_pickup(self):
        tmp = tempfile.mkdtemp(prefix="notewright-test-fix-")
        try:
            Path(tmp, "song.json").write_text(json.dumps({"bpm": 100, "num": 4, "t0": 0, "swing": [0, 1 / 3, 0.5, 5 / 6], "pickup_beats": 1}),
                                              encoding="utf-8")
            s = ear.Song(tmp)
            out = os.path.join(tmp, "fixed.mid")
            ear.write_midi(s, [("Lead", 80, 0, [ear.N(-4, 4, 67), ear.N(0, 1, 69), ear.N(1, 1, 71, 78)])], out)
            notes = [t for t in midi_io.load(out)["tracks"] if t["notes"]][0]["notes"]
            self.assertEqual([n["t"] for n in notes], [3 * 480, 4 * 480, 4 * 480 + 160])
            self.assertEqual([n["v"] for n in notes], [100, 100, 78])
            ear.save_notes(os.path.join(tmp, "fixed_notes.json"), [("Lead", [ear.N(0, 1, 69)])])
            self.assertEqual(json.loads(Path(tmp, "fixed_notes.json").read_text(encoding="utf-8")), {"tracks": [{"name": "Lead", "notes": [[0, 1, 69, 100]]}]})
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_swung_song_maps_straight_transcription_to_swung_cells(self):
        tmp = tempfile.mkdtemp(prefix="notewright-test-fix-")
        try:
            s = make_song(tmp, swing=[0, 1 / 3, 0.5, 5 / 6])
            self.assertAlmostEqual(s.cell_t(1) - s.cell_t(0), s.beat / 3)
            self.assertEqual(s.cell(s.cell_t(7) + 0.01), 7)
            self.assertEqual(sorted({s.q(n)["c"] % 16 for n in s.notes if n["tr"] == 1}), [0, 4, 6, 8, 12])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
