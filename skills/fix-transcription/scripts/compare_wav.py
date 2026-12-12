"""Compare aligned PCM or float WAVs on a constant beat grid. Requires numpy and scipy."""
import argparse
import json
import math

import numpy as np
from scipy.io import wavfile
from scipy.signal import welch


def read(path, start):
    rate, x = wavfile.read(path)
    if x.ndim == 1:
        x = x[:, None]
    if x.shape[1] > 2 or rate < 8000:
        raise ValueError('use mono or stereo at 8 kHz or higher')
    if not 0 <= start < len(x) / rate:
        raise ValueError('first downbeat outside WAV')
    scale = 2 ** (8 * x.dtype.itemsize - 1) if x.dtype.kind in 'iu' else 1
    offset = 128 if x.dtype.kind == 'u' else 0
    x = (x[round(start * rate):].astype(np.float32) - offset) / scale
    if not len(x) or not np.isfinite(x).all():
        raise ValueError('empty or non-finite WAV')
    return rate, x


def measure(x, rate, edges):
    x = x.astype(np.float64)
    power = np.mean(x ** 2)
    if power < 1e-8:  # below -80 dBFS
        return None
    # Average channel powers, preserving wide and anti-phase parts.
    hz, psd = welch(x, rate, nperseg=min(len(x), round(.1 * rate)), axis=0, detrend=False)
    bins = np.histogram(hz[hz < edges[-1]], edges, weights=psd[hz < edges[-1]].mean(axis=1))[0]
    bands = 10 * np.log10(np.maximum(bins * (hz[1] - hz[0]) / power, 1e-5))
    side = np.mean(((x[:, 0] - x[:, -1]) / 2) ** 2) / power
    envelope = np.array([np.sqrt(np.mean(chunk ** 2)) for chunk in np.array_split(x, 16)])
    return (10 * math.log10(power), bands, 100 * side, envelope / np.linalg.norm(envelope))


def compare(reference, render, bpm, beats=4, reference_start=0, render_start=0, limit=8):
    if not math.isfinite(bpm) or bpm <= 0 or beats < 1 or limit < 1:
        raise ValueError('use positive bpm, beats and limit')
    bar = 60 * beats / bpm
    if not .05 <= bar <= 120:
        raise ValueError('bar duration must be between 0.05 and 120 seconds')
    left, right = read(reference, reference_start), read(render, render_start)
    end = min(14000, left[0] // 2, right[0] // 2)
    edges = [v for v in (30, 150, 500, 2000, 6000) if v < end] + [end]
    labels = ['%d-%d' % pair for pair in zip(edges, edges[1:])]
    lengths = [len(x) / sr for sr, x in (left, right)]
    count = math.floor((min(lengths) + .5 / min(left[0], right[0])) / bar)
    if not count:
        raise ValueError('no complete aligned bars')
    active, silent, missing, extra = [], [], [], []
    for i in range(count):
        a, b = [measure(x[round(i * bar * sr):round((i + 1) * bar * sr)], sr, edges)
                for sr, x in (left, right)]
        if a is None or b is None:
            (silent if a is b else missing if b is None else extra).append(i + 1)
            continue
        active.append((i + 1, b[0] - a[0], b[1] - a[1], b[2] - a[2],
                       max(0., 1 - float(a[3] @ b[3]))))
    gain = float(np.median([row[1] for row in active])) if active else None

    def band_dict(values):
        return {k: round(float(v), 2) for k, v in zip(labels, values)}

    def priority(row):
        # Triage only. Never interpret the order as a transcription grade.
        _, level, bands, side, rhythm = row
        return abs(level - gain) + np.mean(abs(bands)) + abs(side) / 10 + 12 * rhythm

    rows = []
    for n, level, bands, side, rhythm in sorted(active, key=priority, reverse=True)[:limit]:
        rows.append(dict(bar=n, reference_s=round(reference_start + (n-1)*bar, 4),
                         render_s=round(render_start + (n-1)*bar, 4), relative_db=round(level - gain, 2),
                         bands_db=band_dict(bands), side_pp=round(float(side), 2), envelope_distance=round(rhythm, 4)))
    return dict(direction='render minus reference', bpm=bpm, beats=beats, complete_bars=count,
                remaining_seconds=[round(max(0, duration - count * bar), 4) for duration in lengths],
                silent_both=silent, silent_render_only=missing, silent_reference_only=extra,
                median_gain_db=round(gain, 2) if active else None,
                median_bands_db=band_dict(np.median([r[2] for r in active], axis=0)) if active else {},
                median_side_pp=round(float(np.median([r[3] for r in active])), 2) if active else None,
                inspect=rows)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('reference')
    p.add_argument('render')
    p.add_argument('--bpm', type=float, required=True)
    p.add_argument('--beats', type=int, default=4, help='beats per bar in BPM units')
    p.add_argument('--reference-start', type=float, default=0, help='first full downbeat in seconds')
    p.add_argument('--render-start', type=float, default=0, help='corresponding downbeat in seconds')
    p.add_argument('--limit', type=int, default=8)
    try:
        print(json.dumps(compare(**vars(p.parse_args())), indent=2, allow_nan=False))
    except (OSError, ValueError) as exc:
        p.error(str(exc))


if __name__ == '__main__':
    main()
