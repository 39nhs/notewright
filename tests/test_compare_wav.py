import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "../skills/fix-transcription/scripts"))
try:
    import numpy as np
    from scipy.io import wavfile
except ImportError:
    np = None
else:
    from compare_wav import compare


@unittest.skipIf(np is None, 'requires numpy and scipy')
class Compare(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.a = Path(folder.name) / 'a.wav'
        self.b = Path(folder.name) / 'b.wav'

    def tone(self, sr, hz):
        return .5 * np.sin(2 * np.pi * hz * np.arange(sr) / sr)

    def test_offset_gain_and_rate(self):
        x = self.tone(44100, 440)
        wavfile.write(self.a, 44100, np.r_[np.zeros(4410), x, x])
        wavfile.write(self.b, 48000, self.tone(48000, 440) / 2)
        report = compare(self.a, self.b, 240, reference_start=.1)
        self.assertEqual(report['remaining_seconds'], [1, 0])
        self.assertAlmostEqual(report['median_gain_db'], -6.02)
        self.assertTrue(all(abs(v) < .01 for v in report['median_bands_db'].values()))
        self.assertEqual(report['inspect'][0]['relative_db'], 0)

    def test_discrepancy_and_antiphase(self):
        x = self.tone(16000, 100)
        y = self.tone(16000, 3000)
        wavfile.write(self.a, 16000, np.r_[x, x])
        wavfile.write(self.b, 16000, np.column_stack([np.r_[x, y], np.r_[x, -y]]))
        row = compare(self.a, self.b, 240, limit=1)['inspect'][0]
        self.assertEqual(row['bar'], 2)
        self.assertGreater(row['bands_db']['2000-6000'], 30)
        self.assertLess(row['bands_db']['30-150'], -30)
        self.assertEqual(row['side_pp'], 100)

    def test_silence_and_invalid_grid(self):
        x = self.tone(8000, 440)
        z = x * 0
        wavfile.write(self.a, 8000, np.r_[x, z, z])
        wavfile.write(self.b, 8000, np.r_[z, x, z])
        report = compare(self.a, self.b, 240)
        json.dumps(report, allow_nan=False)
        self.assertEqual(report['silent_render_only'], [1])
        self.assertEqual(report['silent_reference_only'], [2])
        self.assertEqual(report['silent_both'], [3])
        self.assertIsNone(report['median_gain_db'])
        for bpm in [0, float('nan'), 10]:
            with self.assertRaises(ValueError):
                compare(self.a, self.b, bpm)
