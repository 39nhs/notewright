"""Render a corrected score directly to a stereo master. Optional measured A/B passes against a chosen WAV."""
import argparse
import collections
import hashlib
import json
import math
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import wave

try:
    import numpy as np
    import scipy
    from scipy.io import wavfile
    from scipy.signal import butter, fftconvolve, sosfilt
    from preview_voices import KIT, drum, sr, tone
except ImportError as exc:
    if __name__ != '__main__':
        raise
    print(json.dumps({'ok': False, 'error': str(exc), 'requires': ['numpy', 'scipy']}))
    sys.exit(2)


ALIASES = {
    'bells': 0, 'bell': 0, 'synth lead': 1, 'lead': 1, 'lead (melody)': 1, 'melody': 1,
    'rhythm guitar': 2, 'guitar': 2, 'piano rh': 3, 'keys (chords)': 3, 'keys': 3,
    'piano': 3, 'chords': 3, 'piano lh': 4, 'electric bass': 5, 'bass': 5,
    'drums': 6, 'kit': 6, 'pad': 7, 'roll': 8, 'blip': 8, 'drop': 9,
}
NAMES = ['bells', 'lead', 'guitar', 'piano rh', 'piano lh', 'bass', 'drums', 'pad', 'blip', 'drop']
STRAIGHT = [0, .25, .5, .75]
LIMITS = {'gain_db': (-24, 12), 'pan': (-1, 1), 'send': (0, 1), 'gate': (.1, 2),
          'low_db': (-6, 6), 'high_db': (-6, 6), 'spread': (0, 2),
          'partials': (.2, 3), 'detune': (0, 2), 'noise': (.1, 3), 'attack_ms': (0, 100), 'damping': (0, 15)}


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1048576), b''):
            h.update(block)
    return h.hexdigest()


def role_id(name):
    key = name.strip().lower()
    if key not in ALIASES:
        raise ValueError(f'Assign {name!r} via --map. Roles: {NAMES}')
    return ALIASES[key]


def ranges(text):
    """Inclusive onset bars, with * also covering a pickup."""
    if text == '*':
        return None
    result = []
    for item in str(text).split(','):
        a, _, b = item.partition('-')
        lo, hi = int(a), int(b or a)
        if lo < 1 or hi < lo or item.endswith('-'):
            raise ValueError(f'Invalid bars: {text}')
        result.append((lo, hi))
    return result


def includes(intervals, bar):
    return intervals is None or any(lo <= bar <= hi for lo, hi in intervals)


def controls(mix, names):
    if not isinstance(mix, list):
        raise ValueError('--mix expects a list of changes')
    for row in mix:
        track = row.get('track', '*')
        if track != '*' and track not in names:
            raise ValueError(f'Unknown track: {track}')
        values = {k: v for k, v in row.items() if k not in ('track', 'bars')}
        if not values:
            raise ValueError('Empty mix change')
        for key, value in values.items():
            if key not in LIMITS or type(value) not in (int, float) or not LIMITS[key][0] <= value <= LIMITS[key][1]:
                raise ValueError(f'Invalid mix control {key}={value}. Limits: {LIMITS}')
        yield track, ranges(row.get('bars', '*')), values


def plan(notes, song, profile, mapping):
    """Preserve input event order for reproducible drum noise and summation."""
    bpm, num, start = float(song['bpm']), song.get('num', 4), float(song.get('t0', 0))
    grid = song.get('swing', STRAIGHT)
    exact = profile == 'aoharu'
    if not (math.isfinite(bpm) and bpm > 0 and type(num) is int and num > 0 and math.isfinite(start)
            and start >= 0 and len(grid) == 4 and 0 == grid[0] < grid[1] < grid[2] < grid[3] < 1):
        raise ValueError('Check bpm, num, t0 and swing in song.json')
    if exact and (bpm != 180 or num != 4 or grid != STRAIGHT or start != .071):
        raise ValueError('The aoharu profile requires the original 180 BPM 4/4 grid at 0.071 s')

    def sec(c):
        return c / 12 if exact else (c // 4 + grid[c % 4]) * 60 / bpm

    names = [tr['name'] for tr in notes['tracks']]
    rules = song.get('score_roles', {})
    if not isinstance(mapping, dict) or not isinstance(rules, dict) or (set(mapping) | set(rules)) - set(names):
        raise ValueError('Use exact track names for --map and score_roles')
    if len(names) != len(set(names)):
        raise ValueError('Use unique track names for preview')
    events = []
    for tr in notes['tracks']:
        name = tr['name']
        changes = rules.get(name, {})
        default = mapping.get(name, name)
        changes_by_bar = []
        for voice, bars in changes.items():
            if bars == '*':
                default = voice
            else:
                changes_by_bar.append((ranges(bars), role_id(voice)))
        for cell, length, pitch, provenance in tr['notes']:
            if not all(type(x) is int for x in (cell, length, pitch)) or length <= 0 or not 0 <= pitch <= 127:
                raise ValueError(f'Invalid note in {name} at cell {cell}')
            bar = cell // (num * 4) + 1
            chosen = [role for intervals, role in changes_by_bar if includes(intervals, bar)]
            if len(chosen) > 1:
                raise ValueError(f'Overlapping score_roles in {name}, bar {bar}')
            role = chosen[0] if chosen else role_id(default)
            tag = bar if exact else 1
            if exact and role == 1:
                role = 8 if bar in (32, 84, 100) else 7 if 33 <= bar <= 52 else role
            if exact and role == 5 and bar in (33, 101):
                role = 9
            if role == 6 and pitch not in KIT:
                raise ValueError(f'Unsupported drum key {pitch} at bar {bar}. Use an explicit sampler.')
            if role == 9 and pitch != 50:
                raise ValueError('Drop is a fixed D3 trigger (50), with its own falling pitch')
            if role == 7 and tag not in (35, 36):
                tag = 33 if exact and bar < 37 else 45
            if role == 8:
                tag = 32
            if role == 9 and tag != 101:
                tag = 33
            onset = start + sec(cell)
            duration = length / 12 if exact else sec(cell + length) - sec(cell)
            if round(onset * sr) < 0:
                raise ValueError('Increase t0 to fit the pickup before the first downbeat')
            events.append((name, bar, role, tag, cell, pitch, onset, duration))
    if not events:
        raise ValueError('No notes')
    last = max(e[-2] + e[-1] for e in events)
    if exact and (last > 141.53725 or max(e[1] for e in events) != 101):
        raise ValueError('Use standard for scores other than the 101-bar reference edit')
    return events, round((141.53725 if exact else last + 4) * sr)


def voice_note(role, tag, cell, pitch, duration, rng, values):
    """Shared by the renderer and the timbre fitter, before stereo placement and room sends."""
    t = {7: 1, 8: 1, 9: 5}.get(role, role)
    if t == 6:
        z = drum(pitch, tag, cell, rng, values.get('noise', 1))
    else:
        z = tone(t, tag, pitch, duration * values.get('gate', 1),
                 values.get('partials', 1), values.get('detune', 1))
    if values.get('attack_ms'):
        z *= 1 - np.exp(-np.arange(len(z)) * (1000 / sr / values['attack_ms']))
    if values.get('damping'):
        z *= np.exp(-np.arange(len(z)) * (values['damping'] / sr))
    return z


def synthesize(events, total, mix):
    settings = list(controls(mix, {e[0] for e in events}))
    used = set()
    rng = np.random.default_rng(59)
    dry = np.zeros((total, 2), np.float32)
    room = np.zeros_like(dry)
    for name, bar, role, tag, cell, pitch, onset, duration in events:
        values = {}
        for i, (track, intervals, change) in enumerate(settings):
            if track in ('*', name) and includes(intervals, bar):
                values.update(change)
                used.add(i)
        t = {7: 1, 8: 1, 9: 5}.get(role, role)
        z = voice_note(role, tag, cell, pitch, duration, rng, values)
        if t in (2, 5) and cell % 4:
            z *= .89
        if t == 2 and cell % 6 == 0:
            z *= 1.1
        for control, kind, hz in [('low_db', 'lowpass', 150), ('high_db', 'highpass', 4500)]:
            if values.get(control):
                z += (10 ** (values[control] / 20) - 1) * sosfilt(butter(1, hz, btype=kind, fs=sr, output='sos'), z)
        if values.get('gain_db'):
            z *= 10 ** (values['gain_db'] / 20)
        offset = round(onset * sr)
        z = z[:total - offset]
        defaults = [.18, -.1, -.45 if pitch < 50 else .44, .22, -.19, 0, .15 if pitch in (42, 46) else 0]
        pan = max(-1, min(1, values.get('pan', defaults[t]) * values.get('spread', 1)))
        u = z[:, None] * np.sqrt([1 - pan, 1 + pan])
        dry[offset:offset + len(u)] += u
        room[offset:offset + len(u)] += u * values.get('send', [.32, .21, .09, .28, .19, .01, .085][t])
    if len(used) != len(settings):
        raise ValueError('Mix row(s) without note onsets: ' + str(sorted(set(range(len(settings))) - used)))
    for side in (0, 1):
        x = np.arange(sr * 3) / sr
        ir = sosfilt(butter(2, [290, 7500], fs=sr, btype='bandpass', output='sos'), rng.standard_normal(len(x)))
        ir = ir * np.exp(-x * 2.6) * (x > .027)
        ir /= np.linalg.norm(ir)
        dry[:, side] += fftconvolve(room[:, side], ir.astype('float32'))[:total]
        for delay, gain in [(11025, .43), (22050, .22), (33075, .11)]:
            dry[delay:, side] += room[:-delay, 1 - side] * gain
    dry = np.tanh(dry * 1.65) * .96
    dry[-sr:] *= np.linspace(1, 0, sr)[:, None]
    if not np.isfinite(dry).all():
        raise ValueError('Non-finite audio')
    return (dry * 32767).astype('int16')

def alignment_warning(report):
    # Tail length differences are reported separately. A gap inside the music needs inspection first.
    bars = [row['bar'] for row in report['inspect']]
    gaps = report['silent_render_only'] + report['silent_reference_only']
    return not bars or any(b < max(bars) for b in gaps)


def overlaps(a, b):
    if a is None or b is None:
        return True
    return any(lo <= end and start <= hi for lo, hi in a for start, end in b)


def proposals(report, mix):
    """One conservative intervention per trial. Never infer pitches or instruments from a band."""
    rows = report['inspect']
    if not rows or alignment_warning(report):
        return
    # Compare groups of neighbouring bars, avoiding isolated spikes and quiet tails.
    groups = collections.defaultdict(list)
    for row in rows:
        groups[(row['bar'] - 1) // 4].append(row)
    candidates = []
    for index, group in groups.items():
        if len(group) >= 3:
            delta = float(np.median([row['relative_db'] for row in group]))
            if abs(delta) > 1.5:
                candidates.append((abs(delta), {'bars': f'{index*4+1}-{index*4+4}', 'gain_db': -delta}))
    gain = report['median_gain_db']
    if abs(gain) > .6:
        candidates.append((abs(gain), {'gain_db': -gain}))
    for band, key in [('30-150', 'low_db'), ('6000-14000', 'high_db')]:
        delta = report['median_bands_db'].get(band, 0)
        if abs(delta) > 1:
            candidates.append((abs(delta), {key: -delta}))
    side = report['median_side_pp']
    if abs(side) > .5 and not any('pan' in edit for edit in mix):
        candidates.append((abs(side) / 2, {'spread': .75 if side > 0 else 1.25}))
    for _, row in sorted(candidates, key=lambda item: -item[0]):
        key = next(k for k in row if k != 'bars')
        # Avoid overriding deliberate manual changes or revisiting a rejected control.
        selected = ranges(row.get('bars', '*'))
        if any(key in edit and overlaps(selected, ranges(edit.get('bars', '*'))) for edit in mix):
            continue
        row[key] = round(max(-3., min(3., row[key])), 2)
        yield row


def distance(report):
    """Internal A/B loss on the same active bars, not a perceptual score."""
    if not report['inspect']:
        return None
    errors = []
    for row in report['inspect']:
        errors.append(abs(row['relative_db'] + report['median_gain_db']) +
                      np.mean(np.abs(list(row['bands_db'].values()))) +
                      abs(row['side_pp']) / 10 + 12 * row['envelope_distance'])
    return round(float(np.mean(errors)), 5)


def improves(before, after):
    if not before['inspect'] or not after['inspect']:
        return False
    if any(before[k] != after[k] for k in ('silent_render_only', 'silent_reference_only', 'silent_both', 'complete_bars')):
        return False
    return distance(after) + .005 < distance(before)


def encoder():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError):
        return shutil.which('ffmpeg')


def export(ff, master, path, title):
    if path.suffix == '.wav':
        opts = ['-c:a', 'pcm_s24le']
    else:
        opts = ['-b:a', '224k', '-metadata', 'title=' + title + ' - Score preview']
    subprocess.run([ff, '-nostdin', '-n', '-loglevel', 'error', '-i', str(master.absolute()),
                    '-af', 'volume=-2.5dB', *opts, str(path.absolute())], check=True)


def run(args, folder):
    song = read(args.song)
    mapping = read(args.map) if args.map else {}
    mix = read(args.mix) if args.mix else []
    if not isinstance(mix, list):
        raise ValueError('--mix expects a list')
    if args.rounds and (not args.reference or args.master):
        raise ValueError('--rounds needs --reference and a new synthesis')
    if args.reference_start is not None and not args.reference:
        raise ValueError('--reference-start requires --reference')
    ff = encoder()
    if not ff:
        raise ValueError('Install FFmpeg or imageio-ffmpeg to export previews')
    events, total = plan(read(args.notes), song, args.profile, mapping)
    info = dict(renderer='score-preview-v2', profile=args.profile, song=song, notes=digest(args.notes),
                map=mapping, seed=59, gain_db=-2.5, count=len(events), frames=total, rate=sr,
                roles=dict(collections.Counter(NAMES[e[2]] for e in events)),
                source_sha256=digest(Path(__file__).with_name('preview_voices.py')),
                renderer_sha256=digest(Path(__file__)), trials=[],
                versions=dict(python=platform.python_version(), numpy=np.__version__, scipy=scipy.__version__,
                              ffmpeg=subprocess.check_output([ff, '-version']).splitlines()[0].decode(errors='replace')))
    ext = ['wav', 'mp3'] if args.format == 'both' else [args.format]
    if not args.master:
        ext.append('master')
    if args.reference:
        ext.append('comparison')
    ext.extend(['mix', 'manifest'])
    suffix = {'master': '_master.wav', 'comparison': '.comparison.json', 'mix': '.mix.json', 'manifest': '.json'}
    paths = {e: Path(str(args.prefix) + suffix.get(e, '.' + e)) for e in ext}
    for target in paths.values():
        if target.exists():
            raise FileExistsError(f'Use a fresh prefix. Already exists: {target}')

    def render(label, changes):
        raw = folder / (label + '_master.wav')
        wavfile.write(raw, sr, synthesize(events, total, changes))
        return raw

    def measure(master_file):
        from compare_wav import compare
        test = master_file.with_suffix('.test.wav')
        export(ff, master_file, test, '')
        return compare(args.reference, test, float(song['bpm']), song.get('num', 4),
                       reference_start, song.get('t0', 0), limit=total)

    if args.master:
        master = args.master
        old = read(Path(str(master).removesuffix('_master.wav') + '.json'))
        if not args.mix:
            mix = old.get('mix', [])
        if (old.get('renderer') not in ('score-preview-v1', 'score-preview-v2') or
                any(old[k] != info[k] for k in ('notes', 'song', 'profile', 'map', 'count', 'rate', 'frames', 'seed', 'gain_db'))
                or old.get('mix', []) != mix or old['master'] != digest(master)):
            raise ValueError('Master or inputs differ from the saved manifest')
        info['reused_master'] = old['renderer']
    else:
        master = render('base', mix)
    if args.reference:
        reference_start = args.reference_start if args.reference_start is not None else song.get('t0', 0)
        info['reference'] = dict(file=args.reference.name, sha256=digest(args.reference), start=reference_start)
        baseline = current = measure(master)
        attempted = []
        for index in range(args.rounds):
            change = next((row for row in proposals(current, mix + attempted)
                           if any(includes(ranges(row.get('bars', '*')), e[1]) for e in events)), None)
            if not change:
                break
            attempted.append(change)
            candidate = render(str(index), mix + [change])
            measured = measure(candidate)
            accepted = improves(current, measured)
            info['trials'].append(dict(change=change, before=distance(current), after=distance(measured), accepted=accepted))
            if accepted:
                master, current = candidate, measured
                mix = mix + [change]
        info['comparison'] = dict(before=distance(baseline), after=distance(current),
                                  inspect=[r['bar'] for r in current['inspect'][:8]] if distance(current) else [],
                                  check_alignment=alignment_warning(current),
                                  silent_render_only=current['silent_render_only'],
                                  silent_reference_only=current['silent_reference_only'],
                                  remaining_seconds=current['remaining_seconds'])
    info.update(master=digest(master), mix=mix, exports={})
    with wave.open(str(master), 'rb') as w:
        if (w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()) != (2, 2, sr, total):
            raise ValueError('Unexpected master encoding')
    files = {'master': master}
    for e in ('wav', 'mp3'):
        if e in ext:
            files[e] = folder / ('final.' + e)
            export(ff, master, files[e], song.get('title', args.prefix.name))
            info['exports'][paths[e].name] = digest(files[e])
    info['files'] = {e: path.name for e, path in paths.items()}
    for e, obj in [('mix', mix), ('manifest', info)]:
        files[e] = folder / (e + '.json')
        files[e].write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
    if args.reference:
        files['comparison'] = folder / 'comparison.json'
        files['comparison'].write_text(json.dumps({'before': baseline, 'after': current}, indent=2, allow_nan=False), encoding='utf-8')
    args.prefix.parent.mkdir(parents=True, exist_ok=True)
    for e, path in paths.items():
        with files[e].open('rb') as source, path.open('xb') as output:
            shutil.copyfileobj(source, output)
    return info


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('notes', type=Path, help='fixed_notes.json or draft_notes.json')
    p.add_argument('--song', type=Path, required=True, help='song.json with bpm, num, t0 and optional swing, score_roles')
    p.add_argument('--prefix', type=Path, required=True)
    p.add_argument('--profile', choices=('standard', 'aoharu'), default='standard')
    p.add_argument('--map', type=Path, help='JSON dictionary of track names to voices')
    p.add_argument('--mix', type=Path, help='JSON list of track / bar adjustments')
    p.add_argument('--master', type=Path, help='Reuse a matching _master.wav and its manifest')
    p.add_argument('--format', choices=('both', 'wav', 'mp3'), default='both')
    p.add_argument('--reference', type=Path, help='WAV to match for tone, level and width')
    p.add_argument('--reference-start', type=float, help='First full downbeat in reference, seconds (default song t0)')
    p.add_argument('--rounds', type=int, choices=range(9), default=0, help='Maximum A/B trials against --reference')
    args = p.parse_args()
    try:
        with tempfile.TemporaryDirectory(prefix='score-preview-') as tmp:
            result = run(args, Path(tmp))
        print(json.dumps(dict(ok=True, **result), allow_nan=False))
    except (ValueError, KeyError, TypeError, AttributeError, OSError, subprocess.CalledProcessError, wave.Error) as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}))
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
