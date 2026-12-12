import math
import unittest

from notewright import additive


class MovingPhase(unittest.TestCase):
    def test_drop_preserves_glide_duration_at_every_key(self):
        self.assertEqual([key for key, _, _ in additive.roots(additive.SCORE["score-drop"])], list(range(38, 63)))

    def test_per_partial_decay_is_in_seconds(self):
        voice = {"partials": [[1, 1, .1]], "glide": [[0, 1], [.25, 1]]}
        for rate in [16000, 48000]:
            samples = additive.render(voice, 102.5, seconds=.25, rate=rate)
            self.assertAlmostEqual(samples[rate // 10], math.exp(-1), places=6)

