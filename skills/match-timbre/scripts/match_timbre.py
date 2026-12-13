"""Estimate preview voices from an aligned recording and fit synthesis controls, with resumable validation."""
import argparse
import collections
import json
import math
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'fix-transcription' / 'scripts'))
try:
    import numpy as np
    import scipy
    from scipy.io import wavfile
    from scipy.signal import resample_poly
    import compare_wav as cw
    import preview as pv
except ImportError as exc:
    if __name__ != '__main__':
        raise
    print(json.dumps({'ok': False, 'error': str(exc), 'requires': ['numpy', 'scipy']}))
    sys.exit(2)


# Only audition interchangeable pitched voices. A drop needs an explicit D3 trigger.
PITCHED = (0, 1, 2, 3, 5, 7, 8)
GRID = {'partials': (.4, .7, 1., 1.4, 2.1), 'detune': (0., .5, 1., 1.5, 2.),
        'noise': (.25, .6, 1., 1.6, 2.4), 'attack_ms': (0., 4., 12., 30., 60.),
        'damping': (0., 1., 3., 6., 12.)}
DEFAULT = dict(partials=1., detune=1., noise=1., attack_ms=0., damping=0.)
RATE = pv.sr
WINDOWS = [(0, .032), (.032, .085), (.085, .165), (.165, .285)]
FFT = 8192


def save(path, data):
    """A killed process leaves either the previous complete step or the new one."""
    payload = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, encoding='utf-8', delete=False) as f:
        f.write(payload)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)


def recording(path):
    rate, audio = cw.read(path, 0)
    if rate != RATE:
        divisor = math.gcd(rate, RATE)
        audio = resample_poly(audio, RATE // divisor, rate // divisor, axis=0)
    return audio


def features(audio, pitch, percussion):
    """Channel powers, across attack and decay. Use narrow bands at the scored harmonics under a full mix."""
    if audio.ndim == 1:
        audio = audio[:, None]
    freq = 440 * 2 ** ((pitch - 69) / 12)
    bands = [(30, 150), (150, 500), (500, 2000), (2000, 6000), (6000, 14000)]
    if not percussion:
        bands = [(k * freq - max(18, .022*k*freq), k * freq + max(18, .022*k*freq))
                 for k in range(1, 10) if k * freq < 18000]
    mask = [(max(1, int(lo*FFT/RATE)), int(hi*FFT/RATE)+1) for lo, hi in bands]
    rows = []
    for start, end in WINDOWS:
        part = audio[round(start*RATE):round(end*RATE)]
        if len(part) < 600:
            break
        window = np.hanning(len(part))
        spec = np.abs(np.fft.rfft(part * window[:, None], FFT, axis=0)) ** 2
        spec = spec.mean(axis=1) / (FFT * np.sum(window**2))
        rows.append([spec[a:b].sum() for a, b in mask])
    if not rows:
        return None
    m = np.array(rows)
    if m.sum() < 1e-10:
        return None
    # Relative spectral shape and time profile. Overall gain is a separate mix decision.
    return np.sqrt(m / m.sum())


def examples(events, name, audio, offset, solo, drums):
    """Prefer exposed notes. Sample across the song and keep the same onsets for every candidate."""
    starts = collections.Counter(round(e[6]*RATE) for e in events if solo is False or e[0] == name)
    selected = []
    own = sorted((e for e in events if e[0] == name), key=lambda e: e[6])
    onsets = sorted(set(round(e[6]*RATE) for e in own))
    ends = dict(zip(onsets, onsets[1:]))
    for e in own:
        first = round(e[6]*RATE)
        i = first + round(offset*RATE)
        n = min(round(.285*RATE), ends.get(first, first+RATE) - first, len(audio)-i)
        if i < 0 or n < .06*RATE:
            continue
        selected.append((starts[first], -n, e, i, n))
    # One pitch per onset, at most twelve different times.
    distinct = {}
    for row in sorted(selected):
        distinct.setdefault(row[3], row)
    pool = list(distinct.values())
    if len(pool) > 24:
        pool = pool[:max(24, len(pool)//3)]
    pool.sort(key=lambda row: row[3])
    samples = []
    for ix in np.linspace(0, len(pool)-1, min(len(pool), 12), dtype=int):
        count, _, event, first, n = pool[ix]
        clip = audio[first:first+n]
        feature = features(clip, event[5], drums)
        if feature is None:
            continue
        if not drums:
            # Reject noise-only and off-pitch windows before fitting.
            total = float(np.mean(clip.astype(np.float64)**2))
            window = np.hanning(n)
            freq = 440 * 2 ** ((event[5]-69)/12)
            harmonic = abs((clip.T @ (window * np.exp(-2j*np.pi*freq*np.arange(n)/RATE))) / window.sum())
            if float(np.mean(harmonic**2)) < total * .003:
                continue
        samples.append((event, n, feature, count))
    return samples


def evaluate(samples, role, params):
    errors = []
    for event, n, goal, _ in samples:
        _, _, _, _, cell, pitch, _, duration = event
        tag = {7: 45, 8: 32, 9: 33}.get(role, 1)
        z = pv.voice_note(role, tag, cell, pitch, min(.4, duration), np.random.default_rng(59), params)
        candidate = features(np.pad(z[:n], (0, max(0, n-len(z)))), pitch, role == 6)
        errors.append(1. if candidate is None else max(0., 1. - float((goal * candidate).sum())))
    return round(float(np.mean(errors)), 8)


def split(samples):
    if len(samples) < 4:
        return samples, []
    return [x for i, x in enumerate(samples) if i % 3 != 2], samples[2::3]


def shortlist(train, role):
    """Break close template ties on training examples only, allowing different attacks and partials."""
    subset = train[:4]
    params = {}
    for key in ('partials', 'detune', 'damping', 'attack_ms'):
        if key == 'detune' and role in (5, 8):
            continue
        _, value = min((evaluate(subset, role, dict(params, **{key: value})), value) for value in GRID[key])
        if value != DEFAULT[key]:
            params[key] = value
    return evaluate(train, role, params), params


def classify(samples, original, locked):
    train, test = split(samples)
    roles = [original] if locked else PITCHED
    if not samples:
        return dict(status='no usable onsets', role=original, count=0, ranking=[], params={}, trials=[])
    errors = {role: evaluate(train, role, {}) for role in roles}
    order = sorted(errors, key=errors.get)
    fitted = {}
    isolated = sum(row[3] == 1 for row in samples)
    if not locked and test and isolated >= 2 and errors[order[1]] - errors[order[0]] < .04:
        for role in order[:2]:
            loss, params = shortlist(train, role)
            if loss < errors[role]:
                errors[role], fitted[role] = loss, params
        order = sorted(errors, key=errors.get)
    best = order[0]
    gap = errors[order[1]] - errors[best] if len(order) > 1 else None
    status = 'locked' if locked else 'estimated'
    if not locked:
        if (not test or gap < .006 or errors[best] > .24 or (isolated < 2 and errors[best] > .05) or
                (best != original and evaluate(test, best, fitted.get(best, {})) >= evaluate(test, original, {}))):
            best, status = original, 'uncertain, kept prior'
        if best == 3 and original == 4:
            best = 4
    seed = fitted.get(best, {})
    if seed and evaluate(test, best, seed) >= evaluate(test, best, {}):
        seed = {}
    return dict(status=status, role=best, count=len(samples), held_out=len(test),
                onsets=[round(row[0][6], 5) for row in samples], isolated=isolated,
                ranking=[dict(voice=pv.NAMES[k], error=errors[k]) for k in order],
                margin=round(gap, 6) if gap is not None else None, params=seed, trials=[])


def fit_step(record, samples, control):
    train, test = split(samples)
    role, params = record['role'], record['params']
    prior = evaluate(train, role, params)
    before = evaluate(test, role, params)
    options = [(evaluate(train, role, dict(params, **{control: v})), v) for v in GRID[control]]
    loss, value = min(options)
    trial = dict(params, **{control: value})
    after = evaluate(test, role, trial)
    keep = loss + 1e-5 < prior and after + 1e-5 < before
    record['trials'].append(dict(control=control, value=value, train=[prior, loss],
                                 held_out=[before, after], accepted=keep))
    if keep:
        record['params'] = trial


def inputs(args, song, notes):
    names = [row['name'] for row in notes['tracks']]
    locked = pv.read(args.map) if args.map else {}
    if not isinstance(locked, dict) or set(locked) - set(names):
        raise ValueError('Use exact track names in --map')
    stems = {}
    for spec in args.stem:
        name, sep, file = spec.partition('=')
        if not sep or name not in names or name in stems:
            raise ValueError('--stem expects a unique TRACK=wav')
        stems[name] = Path(file)
    mapping = {}
    for name in names:
        role = locked.get(name, name).strip().lower()
        if name not in locked and role not in pv.ALIASES:
            role = 'drums' if role.startswith(('drum', 'perc')) else 'keys'
        mapping[name] = pv.NAMES[pv.role_id(role)]
    events, frames = pv.plan(notes, song, 'standard', mapping)
    start = args.reference_start if args.reference_start is not None else float(song.get('t0', 0))
    if not math.isfinite(start) or start < 0:
        raise ValueError('Invalid reference downbeat')
    key = dict(schema=1, refine=args.refine, song=pv.digest(args.song), notes=pv.digest(args.notes), reference=pv.digest(args.reference),
               stems={name: pv.digest(file) for name, file in stems.items()}, locked=locked, start=start,
               numpy=np.__version__, scipy=scipy.__version__, code=[pv.digest(Path(f)) for f in
               (__file__, pv.__file__, Path(pv.__file__).with_name('preview_voices.py'), cw.__file__)])
    return mapping, events, frames, stems, key

def verify(args, song, notes, mapping, mix, start):
    """Check the full arrangement after room and saturation. A sample match can still hurt the mix."""
    events, frames = pv.plan(notes, song, 'standard', mapping)
    pcm = pv.synthesize(events, frames, mix)
    with tempfile.TemporaryDirectory(prefix='timbre-') as tmp:
        path = Path(tmp) / 'candidate.wav'
        wavfile.write(path, RATE, (pcm.astype(np.float32) / 32768) * 10**(-2.5/20))
        report = cw.compare(args.reference, path, song['bpm'], song.get('num', 4), start,
                            song.get('t0', 0), limit=frames)
    return report


def refinements(report, roles, events, song):
    """Test oscillator/noise corrections for persistent whole-mix differences."""
    if pv.alignment_warning(report):
        return
    counts = collections.Counter(e[0] for e in events)
    for band, control, voices in [('6000-14000', 'noise', {'drums'}),
                                  ('2000-6000', 'partials', {'guitar', 'lead', 'piano rh', 'bells', 'pad', 'piano lh', 'bass'})]:
        delta = report['median_bands_db'].get(band, 0)
        if abs(delta) < 1:
            continue
        factor = 10 ** (max(-3, min(3, -delta)) / 20)
        for name, _ in counts.most_common():
            if roles[name] in voices and name not in song.get('score_roles', {}):
                yield name, control, factor


def run(args):
    song, notes = pv.read(args.song), pv.read(args.notes)
    mapping, events, frames, stems, key = inputs(args, song, notes)
    folder = args.out
    checkpoint = folder / 'checkpoint.json'
    if args.resume:
        state = pv.read(checkpoint)
        if state['inputs'] != key:
            raise ValueError('Inputs, code, downbeat or library versions changed. Use a new --out.')
    else:
        folder.mkdir(parents=True, exist_ok=True)
        if any(folder.iterdir()):
            raise ValueError('Use --resume with matching inputs or choose a new empty --out')
        state = dict(inputs=key, steps=0, tracks={}, phase='infer')
        save(checkpoint, state)
    initial = state['steps']

    def commit(phase):
        state['phase'] = phase
        state['steps'] += 1
        save(checkpoint, state)
        return args.steps and state['steps'] - initial >= args.steps

    def summary():
        return dict(ok=True, phase=state['phase'], steps=state['steps'], checkpoint=str(checkpoint),
                    estimates={name: dict(status=r['status'], voice=pv.NAMES[r['role']], params=r['params'])
                               for name, r in state['tracks'].items()}, verification=state.get('verification'))

    audio = None
    offset = key['start'] - song.get('t0', 0)
    for name, voice in mapping.items():
        prior = pv.role_id(voice)
        record = state['tracks'].get(name)
        if record and record.get('done'):
            continue
        if name in song.get('score_roles', {}):
            state['tracks'][name] = dict(status='kept explicit sections', role=prior, params={}, done=True)
            if commit('fit'):
                return summary()
            continue
        if name in stems:
            source = recording(stems[name])
        else:
            if audio is None:
                audio = recording(args.reference)
            source = audio
        samples = examples(events, name, source, offset, name in stems, prior == 6)
        if record is None:
            record = classify(samples, prior, name in key['locked'] or prior in (6, 9))
            state['tracks'][name] = record
            if commit('fit'):
                return summary()
        role = record['role']
        controls = ['attack_ms', 'damping']
        if role == 6:
            controls.insert(0, 'noise')
        elif role != 9:
            controls.insert(0, 'partials')
            if role in (0, 1, 2, 3, 4, 7):
                controls.insert(1, 'detune')
        if len(samples) >= 4 and (name in stems or len(mapping) == 1 or
                                  (record['isolated'] >= 2 and record['ranking'][0]['error'] < .24)):
            for control in controls[len(record['trials']):]:
                fit_step(record, samples, control)
                if commit('fit'):
                    return summary()
        record['done'] = True
        save(checkpoint, state)

    candidate = {name: pv.NAMES[r['role']] for name, r in state['tracks'].items()}
    mix = [dict(track=name, **r['params']) for name, r in state['tracks'].items() if r['params']]
    if 'baseline' not in state:
        state['baseline'] = verify(args, song, notes, mapping, [], key['start'])
        if commit('verify'):
            return summary()
    if 'verification' not in state:
        before = state['baseline']
        after = verify(args, song, notes, candidate, mix, key['start']) if mix or candidate != mapping else before
        accept = pv.improves(before, after) and not pv.alignment_warning(before)
        state['verification'] = dict(before=pv.distance(before), candidate=pv.distance(after),
                                     local_fit_accepted=accept, check_alignment=pv.alignment_warning(before),
                                     refinements=[])
        state['selected_roles'] = candidate if accept else mapping
        state['selected_mix'] = mix if accept else []
        state['best'] = after if accept else before
        if commit('refine'):
            return summary()
    checks = state['verification']
    roles = state['selected_roles']
    for _ in range(len(checks['refinements']), args.refine):
        tried = {(row['track'], row['control']) for row in checks['refinements']}
        change = next((c for c in refinements(state['best'], roles, events, song) if c[:2] not in tried), None)
        if not change:
            break
        name, control, factor = change
        params = {row['track']: dict(row) for row in state['selected_mix']}
        row = params.setdefault(name, {'track': name})
        value = round(max(.2, min(3., row.get(control, 1.) * factor)), 4)
        row[control] = value
        trial = list(params.values())
        report = verify(args, song, notes, roles, trial, key['start'])
        keep = pv.improves(state['best'], report)
        checks['refinements'].append(dict(track=name, control=control, value=value, accepted=keep,
                                          before=pv.distance(state['best']), after=pv.distance(report)))
        if keep:
            state['best'], state['selected_mix'] = report, trial
        if commit('refine'):
            return summary()
    checks['after'] = pv.distance(state['best'])
    checks['accepted'] = checks['local_fit_accepted'] or any(row['accepted'] for row in checks['refinements'])
    save(folder / 'roles.json', roles)
    save(folder / 'mix.json', state['selected_mix'])
    save(folder / 'report.json', dict(tracks=state['tracks'], baseline=mapping, proposed=candidate,
                                     proposed_mix=mix, verification=checks, selected_roles=roles,
                                     selected_mix=state['selected_mix']))
    state['phase'] = 'complete'
    save(checkpoint, state)
    return summary()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('reference', type=Path, help='Aligned mono/stereo WAV')
    p.add_argument('notes', type=Path, help='fixed_notes.json')
    p.add_argument('--song', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--map', type=Path, help='JSON of known track names to locked voices')
    p.add_argument('--stem', action='append', default=[], help='Optional aligned TRACK=isolated.wav, repeatable')
    p.add_argument('--reference-start', type=float, help='first full downbeat in WAVs, default song t0')
    p.add_argument('--steps', type=int, help='pause after N more inference/fit/verification steps')
    p.add_argument('--refine', type=int, default=2, choices=range(5), help='Additional full-mix synthesis trials')
    p.add_argument('--resume', action='store_true')
    args = p.parse_args()
    if args.steps is not None and args.steps < 1:
        p.error('--steps must be positive')
    try:
        print(json.dumps(run(args), allow_nan=False))
    except KeyboardInterrupt:
        print(json.dumps({'ok': False, 'error': 'Interrupted. Run with --resume and the same inputs.'}))
        return 130
    except (OSError, ValueError, TypeError, AttributeError, KeyError, IndexError) as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}))
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
