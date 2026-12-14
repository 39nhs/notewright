"""Default instruments, fresh-cache generation, offline reuse and legacy IDs."""
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from notewright import catalog, midiread, orchard, paths, spec


class Orchard(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.dict(os.environ, NOTEWRIGHT_HOME=tmp.name)
        patch.start()
        self.addCleanup(patch.stop)

    def test_discovery_is_lazy(self):
        entries = list(orchard.entries())
        self.assertEqual(len(entries), 79)
        self.assertTrue(all(e["status"] == "available" for e in entries))
        self.assertEqual(catalog.find("piano")[0]["id"], "orchard:willow-piano")
        self.assertEqual(catalog.find("하이햇")[0]["id"], "orchard:studio-kit")
        self.assertEqual(catalog.find("ride", kind="drums")[0]["keymap"]["53"], "ride bell A")
        self.assertEqual(catalog.get("orchard:gm-kit")["keymap"]["60"], "bongo high")
        self.assertEqual(catalog.get("orchard:studio-kit")["keymap"]["60"], "closed hat B")
        self.assertEqual(catalog.resolve("synth:pad")["id"], "synth:pad")
        with self.assertRaisesRegex(catalog.CatalogError, "not cached"):
            catalog.resolve("orchard:studio-kit", auto_fetch=False)
        self.assertFalse(orchard._root().exists())

    def test_bass_presets_are_scoped_and_overridable(self):
        presets = {e["id"]: e for e in orchard.entries() if e.get("bassPreset")}
        self.assertEqual(len(presets), 10)
        self.assertEqual(catalog.find("808")[0]["id"], "orchard:trap-808")
        self.assertEqual(catalog.find("808 kick")[0]["id"], "orchard:boom-808")
        self.assertNotIn("bassPreset", catalog.get("orchard:sub-bass"))
        self.assertNotIn("bassPreset", catalog.get("orchard:circuit-kit"))
        # The gain setting is independent of the sample generation process.
        def substitute(entry):
            region = dict(sample="test.wav", key=34, lo=22, hi=57, lovel=1, hivel=127, volume=0, seq=1)
            return dict(entry, regions=[region], attack=.001, release=.1, status="installed")

        with mock.patch.object(orchard, "materialize", side_effect=substitute):
            for ref, entry in presets.items():
                song, _ = spec.compile(dict(title="Test", bpm=120, instruments={"low": ref}, tracks={
                    "default": dict(instrument="low", effects={"LowPassHz": 3700}),
                    "dry": dict(instrument="low", glide=0, effects={"EqLowDb": 0})},
                    notes={"default": "0 1 34", "dry": "2 1 34"}))
                wet, dry = song["parts"]
                self.assertAlmostEqual(10 ** (wet["effects"]["EqLowDb"] / 20), 1.4, places=5)
                self.assertEqual(wet["effects"]["LowPassHz"], 3700)
                self.assertEqual(wet.get("glide", 0), entry["bassPreset"]["glide"])
                self.assertEqual(wet["layer"], "Bass")
                self.assertEqual(dry["effects"]["EqLowDb"], 0)
                self.assertNotIn("glide", dry)

    @unittest.skipUnless(importlib.util.find_spec("numpy") and importlib.util.find_spec("scipy"), "optional DSP helpers")
    def test_808_samples(self):
        import wave
        import numpy as np
        patches = catalog.fetch("orchard:drill-808")["regions"]
        self.assertEqual(len(patches), 36)
        for patch in (p for p in patches if p["key"] == 30):
            with wave.open(patch["sample"]) as wav:
                rate = wav.getframerate()
                x = np.frombuffer(wav.readframes(rate * 2), dtype="<i2").astype(float)
                self.assertLess(np.max(np.abs(x)), 32000)
                peak = np.argmax(np.abs(np.fft.rfft(x[rate:] * np.hanning(rate))))
                self.assertEqual(peak, 46)

    def test_every_template_and_gm_program(self):
        ids = {e["id"] for e in orchard.entries()}
        for path in (paths.PLUGIN_DIR / "examples").glob("*.json"):
            before = spec.load(path)
            after = json.loads(orchard.template(path.stem, spec.load(path), ""))
            self.assertTrue(set(after.pop("instruments").values()) <= ids)
            del before["instruments"]
            self.assertEqual(before, after)
        for program in range(128):
            self.assertIn(orchard.gm_id(program), ids)
        self.assertEqual(orchard.gm_id(0, drums=True), "orchard:gm-kit")

    def test_midi_keeps_instruments_in_one_family_separate(self):
        song = dict(meter=[(0, 4, 4)], tempo=[(0, 120)], keySignature="C major",
                    tracks=[dict(program=p, drums=False, name=str(p), notes=[[0, 1, k, .7]])
                            for p, k in [(40, 73), (42, 48)]])
        with mock.patch.object(midiread, "read", return_value=song):
            imported = midiread.to_spec("test.mid")
        self.assertEqual(set(imported["instruments"].values()), {"orchard:chamber-strings", "orchard:linden-cello"})

    def test_failed_helper_leaves_no_partial_voice(self):
        result = mock.Mock(returncode=1, stderr="missing numpy")
        with mock.patch.object(orchard.subprocess, "run", return_value=result):
            with self.assertRaisesRegex(ValueError, "NumPy and SciPy"):
                catalog.fetch("orchard:celesta")
        self.assertFalse(list(orchard._root().iterdir()))

    @unittest.skipUnless(importlib.util.find_spec("numpy") and importlib.util.find_spec("scipy"), "optional DSP helpers")
    def test_real_sfz_and_warm_cache(self):
        kit = catalog.fetch("orchard:studio-kit")
        self.assertEqual(len(kit["regions"]), 54)
        self.assertEqual(kit["release"], 8)
        lead = catalog.resolve("orchard:mute-guitar")
        self.assertEqual(lead["layers"], "all")
        self.assertEqual({r["lovel"] for r in lead["regions"]}, {1, 80})
        with mock.patch.object(orchard.subprocess, "run", side_effect=AssertionError("cold cache")):
            cached = catalog.resolve("local:orchard/mute-guitar", auto_fetch=False)
            self.assertEqual(cached["regions"], lead["regions"])
            self.assertEqual(catalog.resolve("orchard:studio-kit", auto_fetch=False)["regions"], kit["regions"])
