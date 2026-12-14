"""Generate one pitched electronic bass from analytic oscillators, never recordings.
Usage: python bass.py DEST trap-808
"""
import argparse
import json
from pathlib import Path

import numpy as np
from scipy.io import wavfile
from scipy.signal import butter, sosfilt

RATE = 32000
TAU = 2 * np.pi

# Start above the played frequency by sweep Hz, then settle exponentially.
# The fundamental has its own path so clipping the colour layer cannot erase it.
#                      sweep, seconds, decay, sustain, edge, click
SHAPES = {
    "boom-808":        (184, .015, .62, 0,   .08, .25),
    "clean-808":       (38,  .012, 1.46, .12, .01, .012),
    "trap-808":        (91,  .014, 1.14, .09, .17, .097),
    "spinz-808":       (128, .011, .82, .02, .31, .15),
    "zay-808":         (70,  .021, .49, .01, .43, .22),
    "drill-808":       (46,  .018, 2.20, .38, .24, .048),
    "phonk-808":       (92,  .016, .93, .13, .62, .14),
    "hardstyle-kick":  (241, .019, .32, 0,   .81, .39),
    "future-bass":     (9,   .021, 1.63, .47, .41, .005),
    "breakcore-bass":  (68,  .009, .53, .24, .58, .079),
}


def tone(slug, key, accent, duration):
    sweep, fall, decay, sustain, edge, click = SHAPES[slug]
    f = 440 * 2 ** ((key - 69) / 12)
    t = np.arange(round(RATE * duration)) / RATE
    rng = np.random.default_rng(82500 + key * 2 + accent)
    phase = TAU * (f * t + sweep * (1 + .09 * accent) * fall * (1 - np.exp(-t / fall)))
    sub = np.sin(phase)
    second = np.sin(2 * phase)
    third = np.sin(3 * phase)
    attack = .025 if slug == "future-bass" else .0008
    level = (1 - np.exp(-t / attack)) * (sustain + (1 - sustain) * np.exp(-t / decay))
    strength = .73 + .4 * accent
    colour = .65 * second + .34 * third
    if slug == "boom-808":
        sub = np.tanh(1.84 * sub)
    elif slug == "trap-808":
        colour = .52 * second + .5 * np.tanh(2.6 * third)
    elif slug == "spinz-808":
        colour = np.tanh(2.9 * (sub + .53 * second)) - .8 * sub + .28 * third
    elif slug == "zay-808":
        colour = np.clip(3.6 * (second + .24 * third), -1, 1) * np.exp(-t * 2.4)
    elif slug == "drill-808":
        colour = np.tanh(1.53 * second + .37 * third) * (.81 + .19 * np.cos(TAU * 1.8 * t))
    elif slug == "phonk-808":
        colour = np.clip(4.7 * (sub + .33 * second + .16 * third), -1, 1) - sub + .39 * third
    elif slug == "hardstyle-kick":
        # A short knock, then a separately shaped, pitched tail.
        level *= (1 - .58 * np.exp(-((t - .071) / .029) ** 2)) * np.exp(-np.maximum(t - .32, 0) * 12)
        colour = np.tanh(4 * second + 1.4 * np.sin(7 * phase)) + .28 * np.sin(13 * phase)
        colour += .68 * np.sin(3 * phase + 1.74 * np.sin(phase)) * np.exp(-t * 16)
    elif slug == "future-bass":
        colour = sum(np.sin(h * phase + .63 * np.sin(TAU * (.29 * h) * t)) / h ** 1.28 for h in range(2, 17))
        colour *= 1 + .45 * np.sin(TAU * 1.7 * t)
    elif slug == "breakcore-bass":
        detune = .92 * np.sin(TAU * 3.17 * t)
        colour = np.tanh(2.1 * (np.sin(2 * phase + detune) + .63 * np.sin(3 * phase - detune)))
        colour *= .8 + .2 * np.cos(TAU * 7.8 * t)
    colour = sosfilt(butter(2, 4700, fs=RATE, output="sos"), colour)
    y = (sub + edge * strength * colour) * level
    # Equal reference for the dry bass body. Track EQ supplies the independent +40% shelf.
    onset = y[int(.07 * RATE):int(.21 * RATE)]
    y *= (.101 + .017 * accent) / np.sqrt(np.mean(onset ** 2))
    n = RATE // 18
    tick = sosfilt(butter(2, (1460, 6150), btype="bandpass", fs=RATE, output="sos"), rng.normal(size=n))
    y[:n] += click * strength * tick * np.exp(-t[:n] * 191)
    y *= np.sin(np.clip((duration - t) / .25, 0, 1) * np.pi / 2) ** 2
    y *= min(1, .93 / np.max(np.abs(y)))
    y[0] = y[-1] = 0
    return np.rint(y * 32767).astype("<i2")


def build(folder, slug):
    data = Path(__file__).resolve().parents[4] / "data" / "orchard.json"
    row = json.loads(data.read_text(encoding="utf-8"))[slug]
    (folder / slug).mkdir(exist_ok=True, parents=True)
    lines = [f'<global> ampeg_attack=0.001 ampeg_release={row["bassPreset"]["release"]}']
    for root in range(row["low"], row["high"] + 1, 2):
        top = min(root + 1, row["high"])
        for layer, (lo, hi) in enumerate([(1, 79), (80, 127)]):
            name = f"{slug}/k{root:03d}v{layer+1}.wav"
            wavfile.write(folder / name, RATE, tone(slug, root, layer, row["sample_seconds"]))
            lines.append(f"<region> lokey={root} hikey={top} pitch_keycenter={root} lovel={lo} hivel={hi} sample={name}")
    (folder / (slug + ".sfz")).write_text("\n".join(lines) + "\n", encoding="ascii")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    parser.add_argument("slug", choices=SHAPES)
    args = parser.parse_args()
    build(args.dest, args.slug)
