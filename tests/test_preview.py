"""Short synthetic signals only. Audio tests need numpy/scipy, export tests also need FFmpeg."""
import argparse
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent / '../skills/fix-transcription/scripts'))
try:
    import numpy as np
    import scipy
except ImportError:
    np = None
else:
    import preview as pv


def score(name='Lead', notes=None):
    return {'tracks': [{'name': name, 'notes': notes or [[0, 4, 60, 78]]}]}


def plan(data, cfg=None, profile='standard', mapping=None):
    return pv.plan(data, cfg or {'bpm': 120}, profile, mapping or {})


@unittest.skipIf(np is None, 'requires numpy and scipy')
class Preview(unittest.TestCase):
    def test_grid_and_mapping(self):
        data = score('Top', [[-1, 1, 60, 78], [0, 1, 61, 64], [16, 2, 62, 100]])
        cfg = {'bpm': 120, 'num': 4, 'swing': [0, 1/3, .5, 5/6], 't0': .5,
               'score_roles': {'Top': {'bells': '1', 'blip': '2-3'}}}
        events, _ = plan(data, cfg, mapping={'Top': 'lead'})
        self.assertEqual([e[2] for e in events], [1, 0, 8])
        self.assertAlmostEqual(events[0][-2], 5/12)
        self.assertAlmostEqual(events[1][-1], 1/6)
        cfg['score_roles']['Top']['pad'] = '3,2'
        with self.assertRaisesRegex(ValueError, 'Overlapping'):
            plan(data, cfg, mapping={'Top': 'lead'})

    def test_reference_articulations_are_opt_in(self):
        cfg = {'bpm': 180, 'num': 4, 't0': .071}
        data = score('Synth lead', [[16*(b-1), 1, 60, 100] for b in (32, 35, 52, 84, 100, 101)])
        data['tracks'] += score('Electric bass', [[512, 22, 50, 78], [1600, 16, 50, 78]])['tracks']
        events, frames = plan(data, cfg, 'aoharu')
        self.assertEqual([e[2] for e in events], [8, 7, 7, 8, 8, 1, 9, 9])
        self.assertEqual(frames, 6241793)
        self.assertEqual([e[2] for e in plan(data, cfg)[0]], [1]*6 + [5, 5])
        with self.assertRaisesRegex(ValueError, '101-bar'):
            plan(score(), cfg, 'aoharu')

    def test_all_roles_render_and_provenance_does_not_set_level(self):
        data = {'tracks': [score(name, [[0, 2, 50, 100]])['tracks'][0] for name in pv.NAMES if name != 'drums']}
        data['tracks'].extend(score('Drums', [[n, 1, p, 78] for n, p in enumerate(pv.KIT)])['tracks'])
        events, frames = plan(data)
        raw = pv.synthesize(events, frames, [])
        self.assertEqual(raw.shape, (frames, 2))
        self.assertLess(np.abs(raw).max(), 32767)
        self.assertGreater(np.abs(raw).max(), 100)
        for tr in data['tracks']:
            tr['notes'][0][-1] = 64
        self.assertTrue(np.array_equal(raw, pv.synthesize(*plan(data), [])))
        self.assertFalse(np.array_equal(raw, pv.synthesize(events, frames, [{'track': 'bells', 'pan': -1, 'gate': .5}])))

    def test_bad_inputs(self):
        for data in [score('Unknown'), score('Drums', [[0, 1, 35, 100]]), score('Drop'),
                     score('lead', [[-2, 2, 64, 78]]), score('keys', [[0, 0, 64, 78]])]:
            with self.assertRaises(ValueError):
                plan(data)
        for change in [{'typo': 1}, {'pan': 2}, {'gain_db': float('nan')}, {'bars': '4-5', 'send': 0}]:
            with self.assertRaises(ValueError):
                pv.synthesize(*plan(score()), [change])

    def test_no_auto_changes_for_silence_or_regression(self):
        r = {'silent_render_only': [1], 'silent_reference_only': [], 'inspect': [{'bar': 2}]}
        self.assertEqual(list(pv.proposals(r, [])), [])
        self.assertFalse(pv.improves({'inspect': []}, r))
        row = dict(bar=1, relative_db=0, bands_db={'30-150': 0}, side_pp=0, envelope_distance=0)
        good = dict(inspect=[row], silent_render_only=[], silent_reference_only=[], silent_both=[],
                    median_gain_db=0, complete_bars=1)
        bad = dict(good, median_gain_db=2)
        self.assertFalse(pv.improves(good, bad))
        self.assertTrue(pv.improves(bad, good))
        self.assertFalse(pv.improves(bad, dict(good, silent_both=[2])))

    def test_export_fit_replay_and_reuse(self):
        if not pv.encoder():
            self.skipTest('FFmpeg unavailable')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'score.json').write_text(json.dumps(score('bells', [[4*i, 4, 60, 78] for i in range(8)])))
            (root / 'song.json').write_text('{"bpm": 120}')
            (root / 'target.json').write_text('[{"gain_db": -3}]')

            def render(prefix, **kwargs):
                options = dict(notes=root/'score.json', song=root/'song.json', profile='standard', prefix=root/prefix,
                               master=None, reference=None, reference_start=None, rounds=0, format='wav', mix=None, map=None)
                options.update(kwargs)
                with tempfile.TemporaryDirectory() as scratch:
                    return pv.run(argparse.Namespace(**options), Path(scratch))

            render('ref', mix=root/'target.json')
            result = render('test', reference=root/'ref.wav', rounds=3)
            self.assertTrue(result['trials'][0]['accepted'])
            self.assertLess(result['comparison']['after'], result['comparison']['before'])
            self.assertEqual(render('replay', mix=root/'test.mix.json')['master'], result['master'])
            self.assertEqual(render('copy', master=root/'test_master.wav')['exports']['copy.wav'], result['exports']['test.wav'])
            with self.assertRaises(FileExistsError):
                render('test')
            (root/'test_master.wav').write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'differ'):
                render('bad', master=root/'test_master.wav')
            self.assertFalse((root/'bad.wav').exists())
