"""Pitched timpani and a GM percussion layout. Run with a new output directory."""
import argparse
from pathlib import Path

import numpy as np
from scipy.io import wavfile

from models import SR, air, rms, tau
from percussion import drum, RATE, hiss


def timpani(key, loud, rng):
    # A struck membrane. The pitch settles as the strongest modes die away.
    t = np.arange(4 * SR) / SR
    freq = 440 * 2 ** ((key - 69) / 12)
    y = np.zeros_like(t)
    for i, ratio in enumerate((1, 1.5, 1.985, 2.46, 2.88, 3.62, 4.04, 5.32)):
        phase = tau * freq * ratio * (t - (.00048 + .00055 * loud) * np.exp(-37 * t))
        decay = np.exp(-t * (1.6 + .59 * i))
        y += np.sin(phase + rng.uniform(-.4, .4)) * decay / ratio ** (1.3 - .46 * loud)
    y += air(t, rng, 90, 1300 + loud * 1800) * (.14 + .22 * loud) * np.exp(-t * 36)
    return y * (1 - np.exp(-620 * t))


def gm(key, rng):
    # Keep extra hi-hat and ride articulations off the GM bongo and conga keys.
    if key == 58:
        t = np.arange(RATE) / RATE
        rattle = hiss(t, rng, 740, 6300) * (.6 + .4 * np.sin(tau * (34 * t - 9 * t * t)))
        return (rattle + np.sin(tau * 441 * t) * np.exp(-48 * t)) * np.exp(-6 * t)
    return drum(3 if key >= 60 else 0, key, rng)


def build(folder, slug):
    kit = slug == 'gm-kit'
    keys = range(35, 82) if kit else range(29, 61)
    rate = RATE if kit else SR
    limits = [(1, 127)] if kit else [(1, 79), (80, 127)]
    lines = ['<global> ampeg_attack=0.001 ' + ('loop_mode=one_shot' if kit else 'ampeg_release=0.55')]
    (folder / slug).mkdir(parents=True, exist_ok=True)
    for key in keys:
        for layer, (lo, hi) in enumerate(limits):
            rng = np.random.default_rng(76000000 + (600000 if kit else 670000) + key * 10 + layer)
            y = gm(key, rng) if kit else timpani(key, layer, rng)
            level = (.21 if key in (35, 36, 38) else .085) if kit else .169
            y *= min(.925 / np.max(abs(y)), level / rms(y[:rate // 12]))
            n = min(len(y) // 6, int(rate * (.035 if kit else .32)))
            y[-n:] *= np.cos(np.linspace(0, np.pi / 2, n)) ** 2
            y[0] = y[-1] = 0
            path = f'{slug}/k{key:03d}v{layer + 1}.wav'
            wavfile.write(folder / path, rate, np.rint(32767 * y).astype('<i2'))
            lines.append(f'<region> key={key} lovel={lo} hivel={hi} sample={path}')
    (folder / (slug + '.sfz')).write_text('\n'.join(lines) + '\n', encoding='ascii')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dest', type=Path)
    parser.add_argument('instrument', choices=['timpani', 'gm-kit'])
    args = parser.parse_args()
    build(args.dest, args.instrument)
