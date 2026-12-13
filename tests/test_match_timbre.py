"""Deterministic synthetic notes only, no network, DAW, FFmpeg or model weights."""
import argparse
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent / '../skills/match-timbre/scripts'))
try:
    import numpy as np
    import scipy
except ImportError:
    np = None
else:
    import match_timbre as mt


@unittest.skipIf(np is None, 'numpy and scipy required')
class TimbreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.song = dict(bpm=120, t0=.1, num=4)
        self.notes = {'tracks': [dict(name='Part A', notes=[[4*i, 3, key, 78] for i, key in
                                                           enumerate((60, 62, 64, 67, 60, 69, 64, 67))])]}
        self.args = argparse.Namespace(reference=self.root/'ref.wav', notes=self.root/'notes.json', song=self.root/'song.json',
                                       map=None, stem=[], out=self.root/'job', reference_start=None, steps=None, resume=False, refine=0)
        mt.save(self.args.notes, self.notes)
        mt.save(self.args.song, self.song)

    def render(self, role, mix=None):
        events, frames = mt.pv.plan(self.notes, self.song, 'standard', {'Part A': role})
        audio = mt.pv.synthesize(events, frames, mix or [])
        return events, audio

    def test_blind_identification_and_held_out_notes(self):
        for voice in ('bells', 'lead', 'guitar', 'piano rh', 'bass', 'pad', 'blip'):
            with self.subTest(voice=voice):
                events, audio = self.render(voice)
                # The scorer only sees the pitches and times plus the signal, with no role hint.
                samples = mt.examples(events, 'Part A', audio.astype(np.float32)/32768, 0, True, False)
                result = mt.classify(samples, 3, False)
                self.assertEqual(mt.pv.NAMES[result['role']], voice)
                self.assertGreater(result['held_out'], 0)

    def test_resume_equivalence_and_changed_inputs(self):
        _, audio = self.render('lead', [{'partials': 1.4, 'detune': 1.5, 'attack_ms': 12, 'damping': 3}])
        mt.wavfile.write(self.args.reference, mt.RATE, audio)
        self.args.steps = 2
        self.assertEqual(mt.run(self.args)['steps'], 2)
        with self.assertRaisesRegex(ValueError, 'resume'):
            mt.run(self.args)
        self.args.resume = True
        self.args.reference_start = .25
        with self.assertRaisesRegex(ValueError, 'changed'):
            mt.run(self.args)
        self.args.reference_start = None
        self.args.steps = None
        resumed = mt.run(self.args)
        self.assertEqual(resumed['phase'], 'complete')
        self.assertEqual(resumed['estimates']['Part A']['voice'], 'lead')
        self.assertTrue(resumed['verification']['accepted'])
        self.assertTrue(mt.pv.read(self.args.out/'mix.json'))
        self.assertEqual(mt.run(self.args), resumed)
        self.args.out = self.root/'whole'
        self.args.resume = False
        mt.run(self.args)
        for name in ('mix.json', 'roles.json', 'report.json'):
            self.assertEqual(mt.pv.read(self.args.out/name), mt.pv.read(self.root/'job'/name))

    def test_locked_assignment_stem_and_silent_fallback(self):
        _, audio = self.render('bells')
        mt.wavfile.write(self.args.reference, mt.RATE, audio * 0)
        stem = self.root/'stem.wav'
        mt.wavfile.write(stem, mt.RATE // 2, audio[::2])
        self.args.stem = ['Part A=' + str(stem)]
        self.args.map = self.root/'lock.json'
        mt.save(self.args.map, {'Part A': 'piano lh'})
        summary = mt.run(self.args)
        self.assertEqual(summary['estimates']['Part A']['status'], 'locked')
        self.assertTrue(summary['verification']['check_alignment'])
        self.assertFalse(summary['verification']['accepted'])
        self.assertEqual(mt.pv.read(self.args.out/'roles.json'), {'Part A': 'piano lh'})
        self.assertEqual(mt.pv.read(self.args.out/'mix.json'), [])

    def test_ambiguous_or_silent_windows_keep_prior(self):
        events, audio = self.render('lead')
        self.assertEqual(mt.examples(events, 'Part A', audio*0, 0, True, False), [])
        samples = mt.examples(events, 'Part A', audio.astype(np.float32)/32768, 0, True, False)
        self.assertEqual(mt.classify(samples[:2], 0, False)['role'], 0)
        self.assertEqual(mt.classify([], 2, False)['role'], 2)

    def test_controls_change_synthesis(self):
        pv = mt.pv
        def note(role, pitch, **values):
            return pv.voice_note(role, 1, 0, pitch, .2, np.random.default_rng(59), values)
        for key, value in [('partials', 2), ('detune', 0), ('damping', 3), ('attack_ms', 12)]:
            self.assertFalse(np.array_equal(note(1, 69), note(1, 69, **{key: value})))
        self.assertFalse(np.array_equal(note(6, 38), note(6, 38, noise=.25)))
