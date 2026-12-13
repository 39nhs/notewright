"""Preview v1 synthesis. Bar tags select the original articulations for the reference profile only."""
import numpy as np
from scipy.signal import butter, sosfilt
sr = 44100
KIT = {36: .25, 37: .12, 38: .26, 39: .25, 41: .7, 42: .13, 45: .6, 46: .29, 48: .5, 49: 2.3, 51: 1.6}


def sin(x):
    return np.sin(x * 2 * np.pi)


def tone(t, b, p, d, partials=1., detune=1.):
    """t: bells, lead, guitar, piano RH/LH, bass. b: articulation tag, p: MIDI key, d: seconds."""
    def ratio(base):
        return base if detune == 1 else 1 + (base - 1) * detune

    f = 440 * 2 ** ((p - 69) / 12)
    tail = 6.6 if b == 101 else [1.6, 0.38, 0.075, 1.1, 0.85, 0.045, 0.5][t]
    x = np.arange(round((d + tail) * sr)) / sr
    a = x * f
    if t == 5 and b in (33, 101):
        freq = np.interp(x * 12, [0, 2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 22], [147, 114, 87, 74, 62, 55, 52, 51, 49, 41, 35, 24])
        return sin(np.cumsum(freq) / sr) * np.interp(x * 12, [0, 2, 6, 8, 10, 12, 14, 16, 22], [0.22, 0.36, 0.42, 0.34, 0.28, 0.19, 0.15, 0.085, 0.018]) * np.minimum(1, x * 85) * np.clip((d - x) * 12, 0, 1)
    if t == 0:
        z = sin(a) + 0.36 * partials * sin(a * 2.006) * np.exp(-x * 4) + 0.28 * sin(a * ratio(0.9991)) + 0.21 * partials * sin(a * 3.992) * np.exp(-x * 11) + 0.13 * partials * sin(a * 5.42) * np.exp(-x * 27)
        env = (1 - np.exp(-x * 500)) * (0.52 * np.exp(-x * 9) + 0.48 * np.exp(-x * (0.64 if b in (33, 101) else 2.5))) * np.exp(-np.maximum(x - d, 0) * (1 if b == 101 else 4))
        return z * env * 0.186
    if t == 1:
        if b in [32, 84, 100]:
            return 0.235 * (sin(a + 0.15 * (1 - np.exp(-x * 300))) + 0.12 * partials * sin(a * 2)) * np.exp(-x * 32) * (1 - np.exp(-x * 920))
        if 33 <= b <= 52:
            z = sin(a) + 0.5 * sin(a * ratio(0.996)) + 0.3 * sin(a * ratio(1.005)) + 0.2 * partials * sin(2 * a)
            env = (1 - np.exp(-x * 6)) * np.exp(-np.maximum(x - d, 0) * 13)
            env *= 0.16 + 0.24 * (x / d) ** 2 if b == 35 else 0.38 + 2.2 * (x / d) ** 5 if b == 36 else np.exp(-x * 0.8)
            return z * env * (0.031 if b < 37 else 0.024)
        bend = 0.035 * sin(x * 5.3) * (1 - np.exp(-x * 6))
        z = sum(((sin(a * k + bend * k) + 0.47 * sin(a * k * ratio(1.004) + bend * k) + 0.43 * sin(a * k * ratio(0.996) + bend * k)) * w * (partials if k > 1 else 1) for k, w in enumerate([0, 1, 0.19, 0.33, 0.13, 0.18, 0.08, 0.08]) if k > 0))
        env = (1 - np.exp(-x * 48)) * np.exp(-np.maximum(x - d + 0.019, 0) * 22) * (0.72 + 0.28 * np.exp(-x * 6))
        return z * env * (0.083 if b < 33 or b >= 85 else 0.056)
    if t in [3, 4]:
        z = sum((w * (partials if k > 1 else 1) * (0.72 * sin(a * k * (1 + 3.5e-05 * k * k)) + 0.28 * sin(a * k * ratio(1.0022))) * np.exp(-x * (k - 1) * 0.8) for k, w in enumerate([0, 1, 0.65, 0.23, 0.16, 0.1, 0.09, 0.04, 0.05]) if k > 0))
        env = (1 - np.exp(-x * 310)) * (0.32 * np.exp(-x * 13) + 0.68 * np.exp(-x * (0.75 + f / 830))) * np.exp(-np.maximum(x - d, 0) * 4.2)
        return z * env * (0.158 if b >= 44 else 0.126)
    if t == 2:
        z = sum(((sin(a * k) + 0.73 * sin(a * k * ratio(1.006))) * (1 if k % 2 else 0.68) / k ** 0.89 * (partials if k > 1 else 1) for k in range(1, 13)))
        z = np.tanh(z * 1.7)
        return z * (1 - np.exp(-x * 320)) * np.exp(-x * 2.9) * np.exp(-np.maximum(x - d + 0.022, 0) * 75) * (0.056 if b < 53 or b >= 69 else 0.04)
    if t == 5:
        z = np.tanh(0.68 * sin(a) + 0.95 * partials * sin(2 * a) + 0.53 * partials * sin(3 * a) + 0.36 * partials * sin(4 * a) + 0.28 * partials * sin(5 * a)) * 1.04
        return z * (1 - np.exp(-x * 350)) * np.exp(-x * 1.8) * np.exp(-np.maximum(x - d + 0.01, 0) * 98) * 0.24


def drum(p, b, c, rng, noise=1.):
    x = np.arange(round(sr * KIT[p])) / sr
    w = rng.standard_normal(len(x)) * noise

    def hp(f):
        return sosfilt(butter(2, f, fs=sr, output='sos', btype='highpass'), w)
    if p == 39:
        return .3 * hp(1100) * np.exp(-x / .045) * np.interp(x, [0, .009, .011, .02, .022], [1, .2, 1, .2, 1])
    if p in (41, 45, 48):
        phase = {41: 92, 45: 125, 48: 165}[p] * x + .55 * (1 - np.exp(-x / .03))
        return (.42 * sin(phase) + .1 * sin(1.59 * phase) * np.exp(-x / .06)) * np.exp(-x / .16) + .05 * hp(900) * np.exp(-x / .008)
    if p == 51:
        return .03 * sin(3150 * x) * np.exp(-x / .25) + .05 * hp(6500) * np.exp(-x / .022) + .022 * hp(9000) * np.exp(-x / .3)
    if p == 36:
        u = 56 * x + 2.48 * (1 - np.exp(-x * 85)) + 0.5 * (1 - np.exp(-x * 600))
        return 0.59 * np.tanh(1.7 * sin(u)) * np.exp(-x * 11) + 0.18 * hp(5500) * np.exp(-x * 230)
    if p == 38:
        z = 0.26 * sin(202 * x + 0.68 * (1 - np.exp(-x * 80))) * np.exp(-30 * x) + 0.25 * hp(1300) * np.exp(-x * 19)
        if b == 44:
            z *= 0.28 + (c % 16 - 12) * 0.18
        if c % 4 == 3 or b in [32, 100]:
            z *= 0.74
        return z
    if p == 37:
        return (0.28 * sin(x * 1750) + 0.11 * hp(3200) + 0.18 * sin(x * 2360)) * np.exp(-x * 90)
    return hp(7200) * np.exp(-x * {42: 46, 46: 17, 49: 3.5}[p]) * {42: 0.124, 46: 0.1, 49: 0.17}[p] * (0.42 if b == 37 else 1)
